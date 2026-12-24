"""Galactic region lookup. Map data by Ben Peddell (klightspeed), MIT licence, see data/."""
import json
from pathlib import Path

_data = json.loads((Path(__file__).parent / "data" / "region_map.json").read_text("utf-8"))
NAMES = _data["regions"]
_rows = _data["regionmap"]


def find_region(x, _y, z):
    """Region number 1-42, or 0 if outside the map."""
    px, pz = int((x + 49985) * 83 / 4096), int((z + 24105) * 83 / 4096)
    if px < 0 or not 0 <= pz < len(_rows):
        return 0
    edge = 0
    for length, region in _rows[pz]:
        edge += length
        if px < edge:
            return region
    return 0
