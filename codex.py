"""What exists, what you've found, and where the rest has been reported."""
import json
import math
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import numpy as np

import config

EMPTY = {
    "name": np.empty(0, "S1"), "pos": np.empty((0, 3)),
    "id64": np.empty(0, np.int64), "region": np.empty(0, np.int16),
}


SOL_ID64 = 10477373803


def drop_bad_positions(d):
    """Some reports lost their coordinates and are stored at 0,0,0, which is Sol."""
    good = d["pos"].any(axis=1) | (d["id64"] == SOL_ID64)
    return d if good.all() else {k: v[good] for k, v in d.items()}


def load_reference():
    """{entryid: {...}} for every biological codex entry."""
    raw = json.loads((config.SRVSURVEY_DIR / "codexRef.json").read_text("utf-8-sig"))
    items = {}
    for e in raw.values():
        if e["hud_category"] != "Biology":
            continue
        name = e["english_name"]
        # "Recepta Umbrux - Orange" -> Recepta; older types use their class, e.g. "Brain Tree"
        genus = name.split()[0] if " - " in name else e["sub_class"]
        items[int(e["entryid"])] = {
            "id": int(e["entryid"]), "name": name, "genus": genus, "reward": e.get("reward") or 0}
    return items


def load_found(fid, region=0):
    """Entry ids you've scanned: anywhere (region=0), or in one region."""
    suffix = f"-{region}" if region else ""
    path = config.SRVSURVEY_DIR / f"{fid}-codex{suffix}.json"
    if not path.exists():
        if region:
            return set()  # nothing found there yet
        raise FileNotFoundError(f"SrvSurvey has no codex progress for this commander ({path})")
    return {int(k) for k in json.loads(path.read_text("utf-8-sig"))["codexFirsts"]}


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


def fetch(entryid):
    """Download every reported location of one entry."""
    req = urllib.request.Request(
        f"{config.DUMP_URL}/Biology/{entryid}.csv", headers={"User-Agent": config.USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return parse_dump(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        return EMPTY  # nobody has reported this one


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
            parsed = fetch(entryid)
            tmp = config.CACHE_DIR / f"{entryid}.tmp"
            with open(tmp, "wb") as f:
                np.savez(f, **parsed)
            os.replace(tmp, self._path(entryid))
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


def best_stops(store, entryids, pos, region=0, radius=2000, limit=200):
    """Systems within radius holding two or more of these entries, most first."""
    stops = {}
    for i in entryids:
        d, rows, dist = store.candidates(i, pos, region)
        near = dist <= radius
        for row, ly in zip(rows[near], dist[near]):
            key = int(d["id64"][row])
            if key not in stops:
                stops[key] = {**_place(d, row, ly), "items": set()}
            stops[key]["items"].add(i)
    many = [s for s in stops.values() if len(s["items"]) > 1]
    many.sort(key=lambda s: (-len(s["items"]), s["distance"]))
    return many[:limit]
