"""Brings the codex list and location map that come with the program (in data/) up to date.

Run it before each release:  python tools/build_index.py
Add --full to rebuild it from nothing, which downloads about 270 MB.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import codex
import nearby

if __name__ == "__main__":
    codex.refresh_reference(codex.SHIPPED_REFERENCE)
    keeper = nearby.MapKeeper(nearby.SHIPPED_PATH)
    if "--full" in sys.argv:
        keeper.index = nearby.Index({})
    before = len(keeper.index.low)
    keeper.update(codex.load_reference())
    print(f"{len(keeper.index.ids)} items, {len(keeper.index.low)} cubes ({len(keeper.index.low) - before:+}), "
          f"{keeper.path.stat().st_size / 1024:.0f} KB")
