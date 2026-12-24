<img src="assets/logo.svg" alt="" width="96" align="right">

# Codex Finder

Lists every Elite Dangerous biological you haven't scanned, with the nearest reported system and its distance from your ship.

## Run it

Double-click `run.bat`. It needs [Python](https://www.python.org/downloads/) 3.11 or later. The first run sets up the packages, which takes a minute, then Codex Finder opens in its own window.

It also needs Microsoft's WebView2 Runtime, which most Windows PCs already have. If yours doesn't, Codex Finder offers to open the download page.

If something goes wrong, **Settings > Open log folder** shows the details.

If your game journals aren't found, **Settings** opens so you can choose the folder. You don't need SrvSurvey, but if you have it, scans it has recorded are counted too.

## Commanders

If you have more than one account, choose a commander at the top of the page. **Follow active commander** shows whoever logged in most recently. Each commander has their own position, scans and route. To include commanders from another Windows user, add their journal folder in **Settings**.

Scans come from your journals, so any made on another PC may be missing. Click an item and press **Mark as scanned** to count it. Items you've marked are listed below the table, where you can unmark them.

Scans from before a save reset aren't counted, nor is anything from the separate Legacy galaxy.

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
| What you've scanned | The game's journals and, if installed, SrvSurvey's `<FID>-codex.json` files (read only) |
| List of biologicals | Canonn Research's codex list |
| Where you are | The game's journals (read only) |
| Reported locations | Canonn Research's public codex files |
| Bodies, arrival distance and gravity | Canonn Research's system lookup |
| System names and positions | Spansh |

The page checks for jumps and new scans every 5 seconds.

## Files

Your settings, marks and downloads are kept in `%LOCALAPPDATA%\Langsoft\CodexFinder`, not in the program's folder. Where this page says `cache/`, it means the one in there.

- `desktop.py`: the Windows app, which shows the page in its own window
- `app.py`: web server and API
- `codex.py`: codex list, SrvSurvey's records, downloads and distance searches
- `progress.py`: adds up what you've scanned, including items marked by hand
- `nearby.py`: works out which location files are worth downloading
- `bodies.py`: finds which body each item is on
- `planner.py`: route planning
- `journal.py`: reads every commander's position and scans
- `regions.py`: galactic region lookup
- `config.py`: settings and finding folders
- `templates/`, `static/`: the page
- `tools/build_index.py`: updates the codex list and map that come with the program (run before each release)
- `tests/`: run with `python -m unittest discover tests`

## For developers

- To work on the page in a browser, run `python app.py` (or press **F5** in VS Code). It opens at http://127.0.0.1:5077.
- To build the `.exe`, run `pip install -r requirements-dev.txt`, then `python -m PyInstaller --noconfirm CodexFinder.spec`. The result is the whole `dist/CodexFinder` folder, not just the `.exe` inside it.

## Thanks to

- [Canonn Research](https://canonn.science), and the commanders who send them reports, for locations, bodies and the codex list
- [Spansh](https://spansh.co.uk) for system names and positions
- [SrvSurvey](https://github.com/njthomson/SrvSurvey) by CMDR Grinning2001 for optional extra scan records
- [EliteDangerousRegionMap](https://github.com/klightspeed/EliteDangerousRegionMap) by Ben Peddell for the galactic region map

## Licence

Codex Finder is free to use, change and share under the [MIT licence](LICENSE). It comes with no warranty.

Codex Finder is an unofficial fan-made tool. It is not affiliated with or endorsed by Frontier Developments. Elite Dangerous is a trademark of Frontier Developments plc.
