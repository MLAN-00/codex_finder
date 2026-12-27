"""What exists, what you've found, and where the rest has been reported."""
import gzip
import json
import math
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import numpy as np

import config

EMPTY = {
    "name": np.empty(0, "S1"), "pos": np.empty((0, 3)),
    "id64": np.empty(0, np.int64), "region": np.empty(0, np.int16),
}


SHIPPED_REFERENCE = Path(__file__).parent / "data" / "codex_ref.json"
SOL_ID64 = 10477373803
# Canonn also has "None", for meetings with Thargoid ships. Those aren't places you can go back to.
CATEGORIES = ("Biology", "Geology", "Cloud", "Anomaly", "Guardian", "Thargoid", "Tourist")


def drop_bad_positions(d):
    """Some reports lost their coordinates and are stored at 0,0,0, which is Sol."""
    good = d["pos"].any(axis=1) | (d["id64"] == SOL_ID64)
    return d if good.all() else {k: v[good] for k, v in d.items()}


def _slim(raw):
    """Just the entries in our categories, and the details used here."""
    return [{k: e.get(k) for k in ("entryid", "name", "english_name", "hud_category", "sub_class", "reward")}
            for e in raw.values() if e.get("hud_category") in CATEGORIES]


def refresh_reference(path=None):
    """Download the latest list of codex entries from Canonn."""
    req = urllib.request.Request(f"{config.CANONN_API_URL}/codex/ref", headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=40) as r:
        raw = r.read()
    entries = _slim(json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw))
    if len(entries) < 0.9 * len(load_reference()):
        raise ValueError(f"Canonn's codex list looks incomplete ({len(entries)} items)")
    config.write_json(path or config.CACHE_DIR / "codex_ref.json", entries)


def _parse_reference(entries):
    items = {}
    for e in entries:
        name = e["english_name"]
        # "Recepta Umbrux - Orange" -> Recepta; older types use their class, e.g. "Brain Tree"
        genus = name.split()[0] if " - " in name else e["sub_class"]
        items[int(e["entryid"])] = {"id": int(e["entryid"]), "name": name, "genus": genus,
                                    # Lists saved by version 0.9 have no category, so they're skipped as damaged
                                    "category": e["hud_category"],
                                    "variant": e["name"].lower(), "reward": e.get("reward") or 0}
    return items


_reference = {}  # (path, modified time) -> parsed list, for the newest file only


def load_reference():
    """{entryid: {...}} for every codex entry in our categories."""
    for path in (config.CACHE_DIR / "codex_ref.json", SHIPPED_REFERENCE):
        try:
            key = path, path.stat().st_mtime_ns
            if key not in _reference:
                items = _parse_reference(json.loads(path.read_text("utf-8")))
                if not items:
                    continue
                _reference.clear()
                _reference[key] = items
                return items
            return _reference[key]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue  # missing or damaged: use the one that came with the program
    return {}


def srvsurvey_found(fid, region=0, since=""):
    """Entry ids SrvSurvey has recorded: anywhere (region=0), or in one region."""
    folder = config.srvsurvey_dir()
    if not folder:
        return set()
    saved = config.read_json(folder / f"{fid}-codex{f'-{region}' if region else ''}.json", {})
    return {int(k) for k, when in (saved.get("codexFirsts") or {}).items() if str(when)[:19] > since[:19]}


def parse_dump(text):
    """Rows are: system, x, y, z, entryid, id64, codex region, body region."""
    seen, names, pos, ids, regions = set(), [], [], [], []
    for line in text.splitlines():
        parts = line.strip().strip('"').rsplit(",", 7)
        if len(parts) != 8:
            continue
        try:
            xyz = [float(p) for p in parts[1:4]]
            id64 = int(parts[5])
            region = int(parts[6] or 0)
        except ValueError:
            continue
        name = parts[0].strip().strip('"')
        if (id64, region) in seen:
            continue
        seen.add((id64, region))
        names.append(name.encode("utf-8"))
        pos.append(xyz)
        ids.append(id64)
        regions.append(region)
    if not names:
        return EMPTY
    return {"name": np.array(names), "pos": np.array(pos),
            "id64": np.array(ids, np.int64), "region": np.array(regions, np.int16)}


def dump_url(entryid):
    """Where Canonn keeps the reported locations of one entry."""
    return f"{config.DUMP_URL}/{load_reference()[entryid]['category']}/{entryid}.csv"


def fetch(entryid, etag=""):
    """(every reported location of one entry, the file's ETag). The locations are None if the ETag still matches."""
    headers = {"User-Agent": config.USER_AGENT, **({"If-None-Match": etag} if etag else {})}
    req = urllib.request.Request(dump_url(entryid), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return parse_dump(r.read().decode("utf-8", "replace")), r.headers.get("ETag") or ""
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, etag
        if e.code == 404:
            return EMPTY, ""  # nobody has reported this one
        raise


class LocationStore:
    """Downloads Canonn's per-entry location files in the background and caches them."""

    def __init__(self):
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self.pool = ThreadPoolExecutor(config.DOWNLOAD_THREADS)
        self.lock = Lock()
        self.data = {}
        self.pending = set()
        self.failed = {}  # entryid -> time of last failure
        self.last_error = None
        self.not_before = 0  # anything downloaded earlier than this is fetched again when next needed

    def refresh(self):
        self.not_before = time.time()
        self.failed.clear()

    def _path(self, entryid):
        return config.CACHE_DIR / f"{entryid}.npz"

    @staticmethod
    def _etag(path):
        try:
            with np.load(path) as z:
                return str(z["etag"])
        except Exception:  # missing, damaged, or saved by an earlier version
            return ""

    def ensure(self, entryids):
        """Load what's cached and queue downloads for anything missing or old."""
        now = time.time()
        for i in entryids:
            path = self._path(i)
            if i not in self.data and path.exists():
                try:
                    with np.load(path) as z:
                        self.data[i] = drop_bad_positions({k: z[k] for k in EMPTY})
                except Exception:  # damaged cache file: just fetch it again
                    path.unlink(missing_ok=True)
            oldest = max(self.not_before, now - config.CACHE_DAYS * 86400)
            fresh = path.exists() and path.stat().st_mtime >= oldest
            recently_failed = now - self.failed.get(i, 0) < 60
            if fresh or recently_failed:
                continue
            with self.lock:
                if i in self.pending:
                    continue
                self.pending.add(i)
            self.pool.submit(self._download, i)

    def _download(self, entryid):
        try:
            path = self._path(entryid)
            parsed, etag = fetch(entryid, self._etag(path) if entryid in self.data else "")
            if parsed is None:
                os.utime(path)  # unchanged, so it's good for another week
                self.failed.pop(entryid, None)
                return
            tmp = config.CACHE_DIR / f"{entryid}.tmp"
            with open(tmp, "wb") as f:
                np.savez(f, etag=etag, **parsed)
            os.replace(tmp, path)
            self.data[entryid] = drop_bad_positions(parsed)
            self.failed.pop(entryid, None)
        except Exception as e:
            self.failed[entryid] = time.time()
            self.last_error = str(e)
        finally:
            with self.lock:
                self.pending.discard(entryid)

    def progress(self, entryids):
        entryids = set(entryids)
        with self.lock:
            pending = len(self.pending & entryids)
        missing = [i for i in entryids if i not in self.data]
        failed = [i for i in missing if i in self.failed]
        return {"total": len(entryids), "ready": len(entryids) - len(missing), "pending": pending,
                "failed": len(failed), "error": self.last_error if failed else None}

    def candidates(self, entryid, pos, region=0):
        """(rows, distances) for one entry, optionally limited to one region."""
        d = self.data.get(entryid, EMPTY)
        dist = np.sqrt(((d["pos"] - np.asarray(pos, float)) ** 2).sum(axis=1))
        rows = np.arange(len(dist))
        if region:
            rows = rows[d["region"] == region]
        return d, rows, dist[rows]


def _place(d, row, dist):
    return {"system": d["name"][row].decode("utf-8"), "id64": str(d["id64"][row]),
            "distance": round(float(dist), 2), "region": int(d["region"][row])}


def nearest(store, entryid, pos, region=0, limit=1, radius=math.inf):
    d, rows, dist = store.candidates(entryid, pos, region)
    out, seen = [], set()
    for k in np.argsort(dist, kind="stable"):
        if dist[k] > radius:
            break
        place = _place(d, rows[k], dist[k])
        if place["id64"] in seen:
            continue
        seen.add(place["id64"])
        out.append(place)
        if len(out) == limit:
            break
    return out


def best_stops(store, entryids, pos, region=0, radius=2000, limit=200, need=None):
    """Systems within radius holding two or more of these entries, most first. need: at least one must be in this set."""
    stops = {}
    for i in entryids:
        d, rows, dist = store.candidates(i, pos, region)
        near = dist <= radius
        for row, ly in zip(rows[near], dist[near]):
            key = int(d["id64"][row])
            if key not in stops:
                stops[key] = {**_place(d, row, ly), "items": set()}
            stops[key]["items"].add(i)
    many = [s for s in stops.values() if len(s["items"]) > 1 and (need is None or s["items"] & need)]
    many.sort(key=lambda s: (-len(s["items"]), s["distance"]))
    return many[:limit]
