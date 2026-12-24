"""Works out who and where you are from the game's journal files (read only)."""
import json
import re
from threading import Lock

import config

LOCATION_EVENTS = ("Location", "FSDJump", "CarrierJump")
_EVENT = re.compile(rb'"event":"(Commander|Loadout|Location|FSDJump|CarrierJump)"')


def _sort_key(path):
    """Newest last. Old journals are named 210131..., newer ones 2022-04-23T...

    Names are used, not modified times: Windows can report a stale time for a
    file the game still has open.
    """
    digits = re.sub(r"\D", "", path.name.split(".")[1])
    return digits if "-" in path.name else "20" + digits


class JournalWatcher:
    def __init__(self, folder=None):
        self.folder = folder or config.JOURNAL_DIR
        self.lock = Lock()
        self.path = None
        self.offset = 0
        self.state = {}

    def _read(self, path, offset, state):
        """Read complete lines from offset, updating state. Returns the new offset."""
        with open(path, "rb") as f:
            f.seek(offset)
            for line in f:
                if not line.endswith(b"\n"):
                    break  # the game is part-way through writing this line
                offset += len(line)
                if not _EVENT.search(line):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("event") == "Commander":
                    state["fid"], state["commander"] = e["FID"], e["Name"]
                elif e.get("event") == "Loadout":
                    state["jump_range"] = e.get("MaxJumpRange")
                elif e.get("event") in LOCATION_EVENTS and e.get("StarPos"):
                    state["system"] = e["StarSystem"]
                    state["pos"] = e["StarPos"]
        return offset

    def current(self):
        """{'fid', 'commander', 'system', 'pos', 'jump_range'}; keys are missing if unknown."""
        with self.lock:
            files = sorted(self.folder.glob("Journal.*.log"), key=_sort_key)
            if not files:
                return {}
            if files[-1] != self.path:
                self.path, self.offset, self.state = files[-1], 0, {}
            self.offset = self._read(self.path, self.offset, self.state)
            if "pos" not in self.state:
                # Sitting at the main menu: use the last place this commander was seen
                for older in reversed(files[:-1][-30:]):
                    past = {}
                    self._read(older, 0, past)
                    same = self.state.get("fid") in (None, past.get("fid"))
                    if "pos" in past and "fid" in past and same:
                        self.state = {**past, **self.state}
                        break
            return dict(self.state)
