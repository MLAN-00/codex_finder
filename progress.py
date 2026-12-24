"""Works out what a commander has scanned, from three sources added together:

  - the game's journals
  - SrvSurvey's records, if it's installed (useful when old journals are gone)
  - items marked by hand on the page
"""
from threading import Lock

import codex
import config
import journal

_lock = Lock()


def _marks():
    """{fid: {region: [entry id, ...]}}, where region 0 means it wasn't for a particular region"""
    return config.read_json(config.DATA_DIR / "marks.json", {})


def marked(fid, region=0):
    mine = _marks().get(fid, {})
    return {i for r, items in mine.items() if not region or r == str(region) for i in items}


def mark(fid, entryid, region, on):
    """Mark an item as scanned. Unmarking removes it everywhere when no region is given."""
    with _lock:
        marks = _marks()
        mine = {r: set(items) for r, items in marks.get(fid, {}).items()}
        if on:
            mine.setdefault(str(region), set()).add(entryid)
        else:
            for r in mine:
                if not region or r == str(region):
                    mine[r].discard(entryid)
        marks[fid] = {r: sorted(items) for r, items in mine.items() if items}
        config.write_json(config.DATA_DIR / "marks.json", marks)


def recorded(fid, me, items, region=0):
    """Entry ids scanned according to the journals and SrvSurvey."""
    by_name = {e["variant"]: i for i, e in items.items()}
    ids = {int(s) if s.isdigit() else by_name.get(s) for s in journal.scanned(me, region)}
    return (ids | codex.srvsurvey_found(fid, region, me["reset"])) & set(items)


def found(fid, me, items, region=0):
    return recorded(fid, me, items, region) | (marked(fid, region) & set(items))
