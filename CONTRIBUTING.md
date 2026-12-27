# Working on Codex Finder

## Run it from source

You need Windows and [Python](https://www.python.org/downloads/) 3.12 or later.

- **As an app:** double-click `run.bat`. The first run sets up the packages.
- **In a browser, for working on the page:** run `python app.py`, or press **F5** in VS Code. It opens at http://127.0.0.1:5077.

Run the tests with `python -m unittest discover tests`. GitHub also runs them on every push.

## Where the data comes from

| What | Source |
|---|---|
| What you've scanned | The game's journals and, if installed, SrvSurvey's `<FID>-codex.json` files (read only) |
| Where you are | The game's journals (read only) |
| List of codex items | Canonn Research's codex list |
| Reported locations | Canonn Research's public codex files |
| Bodies, arrival distance and gravity | Canonn Research's system lookup |
| System names and positions | Spansh |
| Fleet Carriers | Spansh, from commanders' reports |
| Region names in other languages | Elite Dangerous Almanac, which read them from the game |

These are run by volunteers, so please go easy on them: keep results, ask only for what's needed, and don't add requests that repeat quickly.

Canonn has one file per codex item, covering the whole galaxy. `data/location_index.npz` is a rough map of where each has been reported, so the app can skip files with nothing in range. A map refresh asks only for what's been added to each file since last time.

## Files

- `desktop.py`: the Windows app, which shows the page in its own window
- `app.py`: web server and API
- `templates/`, `static/`: the page
- `journal.py`: reads every commander's position and scans
- `progress.py`: adds up what you've scanned, including items marked by hand
- `codex.py`: codex list, SrvSurvey's records, downloads and distance searches
- `nearby.py`: works out which location files are worth downloading
- `bodies.py`: finds which body each item is on
- `planner.py`: route planning
- `carriers.py`: finds Fleet Carriers nearby and along a route
- `regions.py`: galactic region lookup
- `updates.py`: checks for a new version
- `language.py`, `locales/`: the wording in each language
- `themes.py`: matches the Elite theme to a player's HUD. Every theme's colours are at the top of `static/style.css`
- `config.py`: version, settings and finding folders
- `tools/`, `installer/`: for making releases

User data is kept in `%LOCALAPPDATA%\LangForge\CodexFinder`. Set `CODEX_DATA_DIR` to use another folder while testing.

## Translations

Each language has one file in `locales/`, such as `fr.json`. To correct one, edit the text on the right of each line and open a pull request.

- `text` is the app's wording. Keep blanks such as `{system}` exactly as they are; you can move them within the sentence.
- Texts that count things have several forms, such as `one` and `other`. Russian also has `few` and `many`.
- `names` holds item colours and types. Please use the game's own wording. In names with a `*`, that's where the Latin word goes.
- `regions` holds the game's region names, only where they differ from English. Apart from French, the game leaves most in English.

To see your changes, choose the language in **Settings**, then reload the page. The tests check that nothing is missing. If you add wording to the app, put it in `en.json` and every other file.

The installer's one extra question is in `installer/CodexFinder.iss`.

## Make a release

1. Raise `VERSION` in `config.py`.
2. Run `python tools/build_index.py`, so new users start with a recent map.
3. Commit and push, then wait for the tests to pass on GitHub.
4. Push a matching tag. A tag with a dash is marked as a beta:
   ```
   git tag v0.10.0-beta
   git push origin v0.10.0-beta
   ```
5. GitHub builds the installer, portable zip and checksums into a **draft** release. Try them, then press **Publish**.

To build them on your own PC, run `pip install -r requirements-dev.txt`, then `python tools/build_release.py --iscc path\to\ISCC.exe`. That's [Inno Setup](https://jrsoftware.org/isinfo.php)'s compiler; leave the option out to skip the installer.
