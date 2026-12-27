"""Finds which bodies in a system each item was reported on, using Canonn's data.

Clouds and anomalies float in space, so they belong to the whole system. Their body is "".
"""
import gzip
import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import codex
import config

VERSION = 2  # change this to make every system be looked up again
SIGNALS = [c.lower() for c in codex.CATEGORIES]  # leaves out Canonn's guesses
IN_SPACE = ("Cloud", "Anomaly")
log = logging.getLogger("codexfinder")


def _get(path, **params):
    url = f"{config.CANONN_API_URL}/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=40) as r:
        return decode(r.read())


def decode(raw):
    """Canonn always gzips some replies, and urllib doesn't unpack them for us."""
    return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)


def _short(body, system):
    """'Phroea Flyuae AA-A g556 A 2 g' -> 'A 2 g'"""
    return body[len(system) + 1:] if body.lower().startswith(system.lower() + " ") else body


def _listed(record):
    signals = record.get("signals") or {}
    return [item for kind in SIGNALS for item in signals.get(kind) or []]


def parse_dump(dump, system):
    """({item: [body, ...]}, {body: {ls, g}}) from Canonn's full system record."""
    items, details = {}, {}
    system_record = dump.get("system") or {}
    for b in system_record.get("bodies") or []:
        name = _short(b.get("name") or "", system)
        details[name] = {"ls": b.get("distanceToArrival"), "g": b.get("gravity")}
        for item in _listed(b):
            items.setdefault(item, []).append(name)
    for item in _listed(system_record):
        items.setdefault(item, [""])
    return items, details


def parse_reports(reports, system):
    """{item: [body, ...]} from individual commander reports."""
    items = {}
    for r in reports.get("codex") or []:
        in_space = r.get("hud_category") in IN_SPACE
        if r.get("body") or in_space:
            name = "" if in_space else _short(r["body"], system)
            # Some reports name the star the commander arrived at. Nothing listed here is on a star.
            if not in_space and (name.lower() == system.lower() or re.fullmatch("[A-Z]+", name)):
                continue
            found = items.setdefault(r["english_name"], [])
            if name not in found:
                found.append(name)
    return items


class BodyStore:
    def __init__(self):
        self.folder = config.CACHE_DIR / "bodies"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.pool = ThreadPoolExecutor(4)  # go easy on Canonn's server
        self.not_before = 0  # anything cached earlier than this is looked up again

    def refresh(self):
        self.not_before = time.time()

    def _load(self, path):
        try:
            made = path.stat().st_mtime
            if made >= max(self.not_before, time.time() - config.CACHE_DAYS * 86400):
                data = json.loads(path.read_text("utf-8"))
                if data.get("version") == VERSION:
                    return data
        except (OSError, ValueError):
            pass
        return {"version": VERSION}

    def _system(self, id64, system, wanted):
        path = self.folder / f"{id64}.json"
        data = self._load(path)
        before = json.dumps(data)
        problem = None
        if "items" not in data:
            try:
                data["items"], data["details"] = parse_dump(_get("codex/dump", id=id64), system)
            except (OSError, ValueError) as e:
                log.warning(f"No system record for {system}, using commander reports instead: {e}")
                problem, data = e, {"version": VERSION, "items": {}, "details": {}}
        if not data.get("reports_checked") and any(w not in data["items"] for w in wanted):
            # The system record doesn't list everything, so check the individual reports too
            for item, found in parse_reports(_get("getSystemPoi", system=system, odyssey="Y"), system).items():
                data["items"].setdefault(item, found)
            data["reports_checked"] = True
        if json.dumps(data) != before and not problem:  # after a problem, try again next time
            tmp = path.with_name(f"{id64}-{time.monotonic_ns()}.tmp")
            tmp.write_text(json.dumps(data), "utf-8")
            os.replace(tmp, path)
        return {w: [{"body": b, **data["details"].get(b, {})} for b in data["items"].get(w, [])] for w in wanted}

    def lookup(self, requests):
        """[(id64, system, [item, ...])] -> {id64: {item: [{body, ls, g}]}}, or None if it failed."""
        jobs = {id64: self.pool.submit(self._system, id64, system, wanted) for id64, system, wanted in requests}
        out = {}
        for id64, job in jobs.items():
            try:
                out[id64] = job.result()
            except Exception as e:
                log.warning(f"Body lookup failed for system {id64}: {e}")
                out[id64] = None
        return out
