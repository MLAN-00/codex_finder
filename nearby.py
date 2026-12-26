"""Works out which location files are worth downloading.

Canonn publishes one file per codex entry, covering the whole galaxy. The map records which
cubes of space each entry has been reported in, so files with nothing in range can be
skipped. One comes with the program (data/); refreshed copies are kept in the cache folder.

Canonn adds new reports to the end of its files. The map remembers how long each file was,
so a refresh asks only for what has been added since, not the whole 300 MB or so.
"""
import http.client
import logging
import os
import threading
import time
import urllib.parse
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import codex
import config

log = logging.getLogger("codexfinder")

SHIPPED_PATH = Path(__file__).parent / "data" / "location_index.npz"
CELL = 250  # ly
OVERLAP = 200  # bytes fetched again, to check a file has only been added to
MAX_AGE = 86400  # refresh once a day
RETRY_AFTER = 3600  # after a refresh fails
NO_CELLS = np.empty((0, 3), np.int16)


def to_cells(positions):
    return np.unique(np.floor(np.asarray(positions, float) / CELL).astype(np.int16), axis=0).reshape(-1, 3)


_thread = threading.local()


def _request(path, headers):
    """(status, body). Connections are reused: a new one for every file is slow, and harder on the server.

    Unlike the other downloads, this doesn't go through a system proxy.
    """
    for attempt in (1, 2):
        conn = getattr(_thread, "conn", None)
        if conn is None:
            url = urllib.parse.urlsplit(config.DUMP_URL)
            kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
            conn = _thread.conn = kind(url.netloc, timeout=30)
        try:
            conn.request("GET", path, headers=headers)
            r = conn.getresponse()
            return r.status, r.read()
        except (OSError, http.client.HTTPException):
            conn.close()
            _thread.conn = None
            if attempt == 2:  # the first time, it may just have been an idle connection closing
                raise


class Denied(OSError):
    """Canonn's server says this both for files that don't exist and for ones it won't share."""


def _get(entryid, start=0):
    """(whole file?, bytes) from start onwards, or the whole file if that's not possible."""
    headers = {"User-Agent": config.USER_AGENT}
    if start:
        headers["Range"] = f"bytes={start}-"
    status, raw = _request(urllib.parse.urlsplit(codex.dump_url(entryid)).path, headers)
    if status in (200, 206):
        return status == 200, raw
    if status == 404:
        return True, b""  # nobody has reported this one
    if status == 416 and start:
        return _get(entryid)  # the file is now shorter than it was
    if status == 403 and b"<Code>AccessDenied</Code>" in raw:
        raise Denied(f"Canonn's server refused access to the file for {entryid}")
    raise OSError(f"Canonn's server answered with error {status}")


def check(entryid, old=None):
    """The latest (cells, file length, checksum of the file's end) for one entry."""
    cells, length, end = old or (NO_CELLS, 0, 0)
    start = max(length - OVERLAP, 0)
    try:
        whole, raw = _get(entryid, start)
    except Denied:
        if length:
            raise  # there was a file, so keep what we know about it
        return NO_CELLS, 0, 0  # nobody has reported this one
    if not whole:
        seen = length - start
        if zlib.crc32(raw[:seen]) == end:
            added = raw[seen:]
            length += len(added)
        else:
            whole, raw = _get(entryid)  # changed in the middle, so read it all again
    if whole:
        cells, added, length = NO_CELLS, raw, len(raw)
    if added:
        found = codex.drop_bad_positions(codex.parse_dump(added.decode("utf-8", "replace")))["pos"]
        cells = np.unique(np.concatenate([cells, to_cells(found)]), axis=0)
    return cells, length, zlib.crc32(raw[-OVERLAP:])


class Index:
    def __init__(self, entries, made=0):
        """entries: {entryid: (cells, file length, checksum of the file's end)}"""
        self.entries, self.made = entries, made
        self.ids = np.array(list(entries), np.int64)
        cells = [e[0] for e in entries.values()]
        self.low = np.concatenate([NO_CELLS, *cells]).astype(float) * CELL
        self.owner = np.repeat(np.arange(len(cells)), [len(c) for c in cells])

    @classmethod
    def load(cls, path):
        with np.load(path) as z:
            if int(z["cell"]) != CELL:
                raise ValueError("made with a different cube size")
            cells = np.split(z["cells"], np.cumsum(z["counts"])[:-1])
            return cls(dict(zip(z["ids"].tolist(), zip(cells, z["lengths"].tolist(), z["ends"].tolist()))),
                       float(z["made"]))

    def save(self, path):
        entries = self.entries.values()
        tmp = Path(path).with_suffix(".tmp")
        with open(tmp, "wb") as f:
            np.savez_compressed(
                f, cell=CELL, made=self.made, ids=self.ids, counts=np.array([len(e[0]) for e in entries]),
                cells=np.concatenate([NO_CELLS, *(e[0] for e in entries)]),
                lengths=np.array([e[1] for e in entries], np.int64), ends=np.array([e[2] for e in entries], np.int64))
        os.replace(tmp, path)

    def _distance(self, pos):
        """From pos to the closest part of every cube, so nothing in range is ever missed."""
        pos = np.asarray(pos, float)
        gap = np.maximum(np.maximum(self.low - pos, pos - self.low - CELL), 0)
        return np.sqrt((gap ** 2).sum(axis=1))

    def _pick(self, entryids, ok):
        near = set(self.ids[np.unique(self.owner[ok])].tolist())
        # Items newer than the map might be anywhere, so they're always included
        return [i for i in entryids if i in near or i not in self.entries]

    def within(self, entryids, pos, radius):
        """The entries that could have a location within radius of pos."""
        return self._pick(entryids, self._distance(pos) <= radius)

    def along(self, entryids, start, end, percent):
        """The entries that could be visited on a trip with this detour allowance."""
        budget = float(np.linalg.norm(np.asarray(start, float) - np.asarray(end, float))) * (1 + percent / 100)
        return self._pick(entryids, self._distance(start) + self._distance(end) <= budget + 1e-6)


class MapKeeper:
    """Holds the current map, and refreshes it in the background."""

    def __init__(self, path=None, shipped=SHIPPED_PATH):
        self.path = Path(path or config.CACHE_DIR / "location_index.npz")
        self.lock = threading.Lock()
        self.running, self.done, self.total = False, 0, 0
        self.error, self.last_try = None, 0
        maps = []
        for p in (self.path, shipped):
            try:
                maps.append(Index.load(p))
            except (OSError, ValueError, KeyError, zlib.error) as e:
                if p == shipped:
                    log.warning(f"Couldn't read the location map {p}: {e}")
            except Exception as e:  # a damaged file can fail in many ways, and there's another copy
                log.warning(f"Ignoring the damaged location map {p}: {e}")
        maps.sort(key=lambda m: m.made)
        # A map saved by an earlier version may lack items that the shipped one has
        entries = {i: e for m in maps for i, e in m.entries.items()}
        self.index = Index(dict(sorted(entries.items())), maps[-1].made if maps else 0)

    def status(self):
        return {"made": self.index.made, "running": self.running, "done": self.done, "total": self.total,
                "error": self.error}

    def due(self):
        now = time.time()
        return now - self.index.made >= MAX_AGE and now - self.last_try >= RETRY_AFTER

    def start(self):
        """Refresh in the background, unless that's already happening."""
        with self.lock:
            if self.running:
                return
            self.running, self.done, self.total, self.error = True, 0, 0, None
            self.last_try = time.time()
        threading.Thread(target=self._refresh, daemon=True).start()

    def keep_fresh(self):
        """Refresh now if the map is a day old, and keep checking while the program is open."""
        def watch():
            while True:
                if self.due():
                    self.start()
                time.sleep(60)
        threading.Thread(target=watch, daemon=True).start()

    def _refresh(self):
        try:
            try:
                codex.refresh_reference()
            except (OSError, ValueError) as e:
                log.warning(f"Couldn't refresh the codex list, so using the one we have: {e}")
            self.update(codex.load_reference())
        except Exception as e:
            self.error = str(e)
        finally:
            self.running = False

    def update(self, entryids):
        """Bring every entry up to date. Anything that fails keeps its old details."""
        old, new, failed = self.index, {}, []
        self.done, self.total = 0, len(entryids)

        def job(i):
            if len(failed) < 10:  # otherwise we're probably offline, so stop trying
                try:
                    new[i] = check(i, old.entries.get(i))
                except Exception as e:
                    failed.append(e)
            self.done += 1

        with ThreadPoolExecutor(config.DOWNLOAD_THREADS) as pool:
            list(pool.map(job, entryids))
        entries = {**old.entries, **new}
        index = Index(dict(sorted(entries.items())), old.made if failed else time.time())
        if new:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            index.save(self.path)
            self.index = index
        if failed:
            raise OSError(f"Couldn't check every file with Canonn ({failed[0]})")
