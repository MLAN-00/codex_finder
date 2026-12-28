<img src="assets/logo.svg" alt="" width="96" align="right">

# Codex Finder

A free Windows app for Elite Dangerous explorers. It lists every codex item you haven't scanned, from biologicals and geology to anomalies and Guardian sites, with the nearest place each one has been reported and how far it is from your ship.

![Codex Finder listing missing codex items near Sagittarius A*](docs/screenshot.png)

- **Nearest items:** each missing item, its nearest reported system, and which body it's on
- **Best stops:** systems with several things you're missing
- **Route:** plan a trip that picks up missing items along the way
- **Seven categories:** Biology, Geology, Clouds, Anomalies, Guardian, Thargoid and Tourist. Hunt one at a time or all together
- **Carriers:** the nearest Fleet Carriers, with their services, who can land and when they were last seen
- Updates by itself as you jump and scan
- Works with several commanders
- Light, dark and Elite Dangerous themes
- In English, French, German, Spanish, Russian and Brazilian Portuguese

## Install

1. Go to the [Releases page](https://github.com/MLAN-00/codex_finder/releases) and download the file ending in `-setup.exe`.
2. Run it. You don't need to be an administrator.
3. Open **Codex Finder** from the Start menu. It finds your game journals by itself.

To run it without installing, download the `-portable.zip` instead, extract all of it, and run `CodexFinder.exe`.

**Windows may say it "protected your PC".** That's because the app is new and isn't signed yet. Check you downloaded it from the page above, then choose **More info > Run anyway**. Each release lists SHA-256 checksums if you'd like to check the file.

You need 64-bit Windows 10 or 11.

## Using it

**Choose how far to look.** The **Within** slider goes from 50 to 100,000 ly. Only items reported within that distance are listed and downloaded, so a bigger distance means more downloads.

**Choose what to hunt.** **Category** picks one kind of item, such as Geology, and **Type** narrows it further. They apply to the list, the best stops and new routes. Leave Category on **All** to pick up different kinds in one trip. Best stops lists systems with at least one item of the chosen type, and counts everything else you're missing there from the chosen category.

**Plan a route.** On the **Route** tab, enter a destination and a detour allowance. 5% means the whole trip may be up to 5% longer than a straight line. **Max stops** is optional. The route starts from "Measuring from", and uses the "Count as missing", "Category" and "Type" choices. It stays the same as you fly, and stops tick themselves off once you've scanned everything there or moved on. Press **Plot route** again to plan afresh from where you are.

**Find a Fleet Carrier.** The line above the list shows the nearest one that suits you. The **Carriers** tab lists more, and is where you choose who can land, how recently it was seen and the services you need, such as Vista Genomics.

**Stop at carriers on a route.** Tick **Suggest carriers** on the Route tab. The best match for each leg, using the filters on the Carriers tab, appears between your stops, with the distance it adds. Press **Add stop** to include it. This can take the trip over your detour allowance. **Check carriers** looks up the ones you've added again, and warns you if they've moved or changed who can land. Plotting a new route removes them.

**Switch commander.** If you have more than one account, a menu appears at the top. **Follow active commander** shows whoever logged in most recently. Each commander has their own position, scans and route.

**Get the latest reports.** **Update locations** fetches the newest reports for the items you're looking at. They also renew every 7 days. **Refresh map** checks for items reported in new areas, and happens by itself once a day while the app is open.

**Update the app.** When there's a new version, a banner appears at the top with a download for the kind of copy you have, the installer or the portable zip. Close Codex Finder before running the installer. For the portable version, extract the new zip and use that folder instead. Your settings and scans are kept either way. **Not now** hides the banner until the next version.

**Change the theme.** **Settings > Theme** has System, Light, Dark and Elite Dangerous. The Elite theme uses your own HUD colours if you've changed them in the game. You can also paste a theme link from the [HUD colour theme editor](https://arkku.com/elite/hud_editor/).

![Codex Finder in the Elite Dangerous theme](docs/screenshot-elite.png)

**Change the language.** It follows the language you play the game in. To choose another, use **Settings > Language**.

## Questions

**It can't find my journals.** Open **Settings** and choose the folder with files named `Journal.….log`. You can also add another Windows user's folder there.

**It says I'm missing something I've scanned.** Scans are read from the journals on this PC, so any made on another PC may be missing. Click the item and press **Mark as scanned**. You can undo this below the table. Scans from before a save reset, or from the separate Legacy galaxy, don't count.

**Do I need SrvSurvey?** No. If you have it, scans it has recorded are counted too.

**Is there somewhere closer?** Possibly. Locations are reports from other commanders, so there may be a nearer one nobody has reported.

**The carrier isn't there!** Carriers move. The app shows where another commander last reported each one, and it may have jumped since. Check the Galaxy Map before relying on one, especially if it was seen a while ago. For some carriers, nobody has recorded who can land.

**What does "System-wide" mean?** Clouds and anomalies float in space, so they're listed for the system, not a body.

**Where are the Thargoid ships?** Interceptors, scouts and hunters are left out, because reports of them are past encounters, not places to visit. Some Thargoid sites that are listed may be gone too.

**What does "Jumps" mean?** The fewest possible jumps, using your ship's best range from the journal. It ignores neutron boosts and gaps between stars.

**A translation reads oddly.** The translations are machine-made first drafts, and corrections from native speakers are very welcome. [Report it](https://github.com/MLAN-00/codex_finder/issues), or see [how to edit them](CONTRIBUTING.md#translations). Colours may be named differently from the game.

**Something went wrong.** **Settings > Open log folder** has the details. Please include them if you [report a problem](https://github.com/MLAN-00/codex_finder/issues), but check them for anything private first.

## Privacy

- Your journals are read on your PC and never uploaded. They're never changed.
- For the Elite theme, it also reads the game's HUD colour file. That's never changed either.
- To look things up, the app sends system names and system ID numbers to Canonn and Spansh. These can include where you are or where you're going. To find carriers, it sends Spansh your position, or the place you're measuring from, when you open the app, move or change the filters. For carriers on a route, it sends points along the way. It doesn't send your commander name or account ID.
- It asks GitHub whether there's a new version when it opens, then once a day. You can turn this off in **Settings**.
- There are no adverts, accounts or tracking.
- Settings and downloads are kept in `%LOCALAPPDATA%\LangForge\CodexFinder`.

## Support

Codex Finder is free, and every feature always will be. If it's been useful, you can [buy me a coffee on Ko-fi](https://ko-fi.com/langforge). It's entirely optional.

## Thanks to

- [Canonn Research](https://canonn.science), and the commanders who send them reports, for locations, bodies and the codex list
- [Spansh](https://spansh.co.uk) for system names and positions, and Fleet Carriers
- [SrvSurvey](https://github.com/njthomson/SrvSurvey) by CMDR Grinning2001 for optional extra scan records
- [EliteDangerousRegionMap](https://github.com/klightspeed/EliteDangerousRegionMap) by Ben Peddell for the galactic region map
- [Elite Dangerous Almanac](https://github.com/Elite-Dangerous-Almanac/Almanac-Core) for the game's region names in other languages
- Kimmo Kulovesi's [HUD colour theme editor](https://arkku.com/elite/hud_editor/), whose theme links the app can read

## Licence

Codex Finder is free to use, change and share under the [MIT licence](LICENSE). It comes with no warranty. Licences for the software it's built with are in the app's `_internal\licences` folder.

Codex Finder is an unofficial fan-made tool. It is not affiliated with or endorsed by Frontier Developments. Elite Dangerous is a trademark of Frontier Developments plc.

Want to help, or build it yourself? See [CONTRIBUTING.md](CONTRIBUTING.md).

<p align="center"><img src="docs/langforge-banner.png" alt="Made by LangForge" width="600"></p>
