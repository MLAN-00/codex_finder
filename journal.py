"""Reads every commander's position and scans from the game's journal files (read only).

What's been read is saved, so only the first start has to go through every file. Scans stay
saved even if old journals are deleted later.
"""
import json
import logging
import os
import re
import time
from threading import Lock

import config
import regions

log = logging.getLogger("codexfinder")

VERSION = 1  # change this to make everything be read again
ACTIVE_FILES = 5  # the newest files are checked every time; older ones only once per start
SAVE_EVERY = 30  # seconds
LEGACY_SPLIT = "2022-11-29"  # from here on, version 3.8 is a separate galaxy with its own progress
LOCATION_EVENTS = ("Location", "FSDJump", "CarrierJump")
_EVENT = re.compile(
    rb'"event":"(Fileheader|Commander|ClearSavedGame|Loadout|Location|FSDJump|CarrierJump|CodexEntry|ScanOrganic)"')


def _sort_key(path):
    """Newest last. Old journals are named 210131..., newer ones 2022-04-23T...

    Names are used, not modified times: Windows can report a stale time for a
    file the game still has open.
    """
    parts = path.name.split(".")
    digits = re.sub(r"\D", "", parts[1])
    return digits if "-" in parts[1] else "20" + digits, parts[2]


def newest_file(folders):
    """The latest journal in any of these folders, or None."""
    latest = []
    for d in folders:
        try:
            latest.append(max(d.glob(config.JOURNALS), key=_sort_key))
        except (OSError, IndexError, ValueError):
            continue  # unreadable, or none there
    return max(latest, key=_sort_key, default=None)


def _empty_commander():
    # Scans are {region: {item: when}}. Items are codex entry numbers, or the variant's name in the game.
    return {"name": "", "session": "", "reset": "", "place": None, "jump_range": None, "scans": {}}


class Folder:
    """Everything known from one journal folder."""

    def __init__(self, path, saved=None):
        self.path = path
        saved = saved or {}
        self.files = saved.get("files", {})
        self.commanders = saved.get("commanders", {})
        self.checked = set()
        self.changed = False

    def saved(self):
        return {"files": self.files, "commanders": self.commanders}

    def update(self):
        try:
            paths = sorted(self.path.glob(config.JOURNALS), key=_sort_key)
        except (OSError, IndexError):
            return
        newest = {p.name for p in paths[-ACTIVE_FILES:]}
        previous = None
        for p in paths:
            if p.name in newest or p.name not in self.checked:
                try:
                    self._read(p, previous)
                    self.checked.add(p.name)
                except OSError:
                    pass  # locked or just deleted: try again next time
            previous = p

    def _read(self, path, previous):
        f = self.files.get(path.name)
        if f is None:
            f = {"offset": 0, "fid": None, "system": None, "region": 0, "legacy": False}
            # Long sessions continue in a second file, which may not repeat who's playing
            if previous and _sort_key(previous)[0] == _sort_key(path)[0]:
                f = {**self.files.get(previous.name, f), "offset": 0}
        with open(path, "rb") as journal:
            journal.seek(f["offset"])
            for line in journal:
                if not line.endswith(b"\n"):
                    break  # the game is part-way through writing this line
                f["offset"] += len(line)
                self.changed = True
                if _EVENT.search(line):
                    try:
                        self._event(json.loads(line), f)
                    except (ValueError, KeyError, TypeError):
                        continue  # damaged line
        self.files[path.name] = f

    def _event(self, e, f):
        kind, when = e["event"], e["timestamp"]
        if kind == "Fileheader":
            f["legacy"] = str(e.get("gameversion", "")).startswith("3.") and when >= LEGACY_SPLIT
        if f["legacy"]:
            return
        if kind == "Commander":
            f["fid"] = e["FID"]
        me = self.commanders.setdefault(f["fid"], _empty_commander()) if f["fid"] else None
        if kind == "ClearSavedGame" and e.get("FID"):
            reset = self.commanders.setdefault(e["FID"], _empty_commander())
            reset["reset"] = max(reset["reset"], when)
        elif me is None:
            return
        elif kind == "Commander":
            if when >= me["session"]:
                me["session"], me["name"] = when, e["Name"]
        elif kind == "Loadout":
            if e.get("MaxJumpRange") and when >= (me["jump_range"] or [""])[0]:
                me["jump_range"] = [when, e["MaxJumpRange"]]
        elif kind in LOCATION_EVENTS:
            if e.get("StarPos"):
                f["system"], f["region"] = e.get("SystemAddress"), regions.find_region(*e["StarPos"])
                if when >= (me["place"] or [""])[0]:
                    me["place"] = [when, e["StarSystem"], e["StarPos"]]
        elif kind == "CodexEntry":
            number = re.search(r"\d+", e.get("Region") or "")
            self._scan(me, int(number[0]) if number else f["region"], str(e["EntryID"]), when)
        elif kind == "ScanOrganic" and e.get("Variant"):
            here = f["region"] if e.get("SystemAddress") == f["system"] else 0
            self._scan(me, here, e["Variant"].lower(), when)

    @staticmethod
    def _scan(me, region, item, when):
        items = me["scans"].setdefault(str(region), {})
        items[item] = max(items.get(item, ""), when)


class JournalWatcher:
    def __init__(self, dirs=None, save_path=None):
        self.dirs = dirs or (lambda: [d for d, _ in config.journal_dirs()])
        self.save_path = save_path or config.DATA_DIR / "journals.json"
        self.lock = Lock()
        self.last_save = -SAVE_EVERY
        saved = config.read_json(self.save_path, {})
        self.saved = saved.get("folders", {}) if saved.get("version") == VERSION else {}
        self.folders = {}

    def update(self):
        """{fid: details} for every commander in the chosen folders, brought up to date."""
        with self.lock:
            current = []
            for d in self.dirs():
                key = os.path.normcase(str(d))
                if key not in self.folders:
                    self.folders[key] = Folder(d, self.saved.get(key))
                self.folders[key].update()
                current.append(self.folders[key])
            self._save()
            return self._merge(current)

    def save(self):
        """Save anything read since the last save, before closing."""
        with self.lock:
            self._save(0)

    def _save(self, wait=SAVE_EVERY):
        if not any(f.changed for f in self.folders.values()) or time.monotonic() - self.last_save < wait:
            return
        self.saved.update({k: f.saved() for k, f in self.folders.items()})
        try:
            config.write_json(self.save_path, {"version": VERSION, "folders": self.saved})
        except OSError as e:
            log.warning(f"Couldn't save what's been read from the journals: {e}")
        self.last_save = time.monotonic()
        for f in self.folders.values():
            f.changed = False

    @staticmethod
    def _merge(folders):
        out = {}
        for folder in folders:
            for fid, new in folder.commanders.items():
                me = out.setdefault(fid, _empty_commander())
                if new["session"] >= me["session"]:
                    me["session"], me["name"] = new["session"], new["name"]
                me["reset"] = max(me["reset"], new["reset"])
                for k in ("place", "jump_range"):
                    me[k] = max(me[k] or [""], new[k] or [""], key=lambda v: v[0])
                for region, items in new["scans"].items():
                    mine = me["scans"].setdefault(region, {})
                    for item, when in items.items():
                        mine[item] = max(mine.get(item, ""), when)
        for me in out.values():
            place, jump = me.pop("place"), me["jump_range"]
            me["system"], me["pos"] = place[1:] if len(place) > 1 else (None, None)
            me["jump_range"] = jump[1] if len(jump) > 1 else None
        return {fid: me for fid, me in out.items() if me["name"]}


def scanned(me, region=0):
    """What this commander has scanned: anywhere (region=0), or in one region."""
    chosen = me["scans"].values() if not region else [me["scans"].get(str(region), {})]
    return {item for items in chosen for item, when in items.items() if when > me["reset"]}
