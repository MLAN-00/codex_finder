# Codex Finder

Lists every Elite Dangerous biological you haven't scanned, with the nearest reported system and its distance from your ship.

## Run it

1. Double-click `run.bat`. The first run sets up Python packages, then your browser opens at http://127.0.0.1:5077.
2. To run it from VS Code instead, open this folder, open `app.py`, choose the `.venv` interpreter if asked, and press **F5** > **Python File**.

## Choose how far to look

The **Within** slider sets how far from your position to search, from 50 to 100,000 ly. It starts at 1,000 ly. You can also type a distance.

Only items reported within that distance are listed and downloaded. Plotting a route downloads only the items reported within its detour allowance. A bigger distance means more downloads. Files are kept in `cache/` and renewed after 7 days when next needed, or after you press **Update locations**.

Canonn has one file per item, covering the whole galaxy, so each file also holds locations outside your distance. `data/location_index.npz` is a rough map of where each item has been reported, which tells the program which files it can skip.

The map refreshes itself once a day while the program is open, or when you next open it. **Refresh map** does it straight away, and the text beside it shows how many days ago it was last done. A refresh asks Canonn only for reports added since last time, so it's usually a small download. The refreshed map is kept in `cache/`.

## Plot a route

On the **Route** tab, enter a destination and a detour allowance. 5% means the whole trip may be up to 5% longer than a straight line. **Max stops** is optional. The route starts from "Measuring from", and uses the "Count as missing" and "Type" choices.

The route stays fixed as you fly. Stops tick themselves off once you've scanned everything there, or moved on. You can also tick them by hand. Press **Plot route** again to plan afresh from where you are.

"Jumps" is the fewest possible, using your ship's best jump range from the journal. It ignores neutron boosts and gaps between stars.

## Where the data comes from

| What | Source |
|---|---|
| What you've scanned | SrvSurvey's `<FID>-codex.json` files (read only) |
| Where you are | The newest game journal (read only) |
| Reported locations | Canonn Research's public codex files |
| Bodies, arrival distance and gravity | Canonn Research's system lookup |
| System names and positions | Spansh |

SrvSurvey must be running while you play for new scans to count. The page checks for jumps and new scans every 5 seconds.

## Files

- `app.py`: web server and API
- `codex.py`: codex list, your progress, downloads and distance searches
- `nearby.py`: works out which location files are worth downloading
- `bodies.py`: finds which body each item is on
- `planner.py`: route planning
- `journal.py`: reads your commander and position
- `regions.py`: galactic region lookup
- `config.py`: folders, port and cache age
- `templates/`, `static/`: the page
- `tools/build_index.py`: updates the map that comes with the program (run before each release)
- `tests/`: run with `python -m unittest discover tests`
