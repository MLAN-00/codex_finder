"""Codex Finder: the nearest reported location of every codex item you haven't scanned."""
import json
import logging
import math
import os
import random
import secrets
import threading
import urllib.parse
import urllib.request
import webbrowser
from functools import lru_cache
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

import bodies
import carriers
import codex
import config
import language
import nearby
import planner
import progress
import regions
import themes
import updates
from journal import JournalWatcher
from language import t

HERE = Path(__file__).parent
app = Flask(__name__)
app.json.sort_keys = False
app.config["MAX_CONTENT_LENGTH"] = 5_000_000
TOKEN = secrets.token_urlsafe(24)  # only our own page is given this, so other websites can't use the API
log = logging.getLogger("codexfinder")
journal = JournalWatcher()
store = codex.LocationStore()
location_map = nearby.MapKeeper()
body_store = bodies.BodyStore()


class UserError(Exception):
    """A problem worth showing on the page. Takes the name of a text in locales/."""

    def __init__(self, key, **values):
        super().__init__(t(key, **values))


@app.errorhandler(UserError)
def show_error(e):
    return jsonify(error=str(e)), 400


@app.before_request
def only_our_page():
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        return "", 403  # another site's address pointed at this PC
    if request.path.startswith("/api/") and not secrets.compare_digest(
            request.headers.get("X-Codex-Token", "").encode(), TOKEN.encode()):
        return jsonify(error=t("error_restarted")), 403


def number(name, default, low, high):
    """A numeric query parameter, kept within limits."""
    try:
        return min(max(float(request.args.get(name) or default), low), high)
    except ValueError:
        raise UserError("error_number", name=name)


def search_radius():
    return number("radius", 1000, 1, 100000)


def commander():
    """(id, details, everyone): the one chosen in the menu, or whoever started playing most recently."""
    everyone = journal.update()
    if not everyone:
        return None, None, {}
    chosen = config.settings()["commander"]
    fid = chosen if chosen in everyone else max(everyone, key=lambda f: everyone[f]["session"])
    return fid, everyone[fid], everyone


def position(me):
    """Where to measure from: the place the page asks about, or the ship."""
    try:
        pos = [float(request.args[k]) for k in "xyz"] if "x" in request.args else me.get("pos")
    except (KeyError, ValueError):
        raise UserError("error_position")
    if not pos:
        raise UserError("error_system")
    return pos


def context():
    """Position, scope, and the entries in the chosen category, for this request."""
    fid, me, _ = commander()
    if not fid:
        raise UserError("error_journals")
    pos = position(me)
    try:
        region = int(request.args.get("region", 0))
    except ValueError:
        raise UserError("error_position")
    if not 0 <= region < len(regions.NAMES):
        raise UserError("error_region")
    category = request.args.get("category", "")
    if category and category not in codex.CATEGORIES:
        raise UserError("error_category")
    items = {i: e for i, e in codex.load_reference().items() if category in ("", e["category"])}
    found = progress.found(fid, me, items, region)
    return pos, region, items, found, [i for i in items if i not in found]


def overview(items, found, wanted):
    """How much of the chosen category is done, and the types still missing from it."""
    return {"found": len(found), "total": len(items), "genera": sorted({items[i]["genus"] for i in wanted})}


# The game's rare coffees. The button names a different one each time the page opens.
COFFEES = ("Void Extract Coffee", "Goman Yaupon Coffee", "CD-75 Kitten Brand Coffee", "Any Na Coffee")


def page_choices():
    """What the page has been asked to remember: filters, distances and each commander's route."""
    return config.read_json(config.DATA_DIR / "page.json", {})


saving = threading.Lock()


@app.post("/api/choices")
def save_choices():
    """Takes {name: text}, or null to forget one."""
    d = request.get_json()
    if not isinstance(d, dict) or not all(v is None or isinstance(v, str) for v in d.values()):
        raise UserError("error_choices")
    with saving:
        config.write_json(config.DATA_DIR / "page.json",
                          {k: v for k, v in {**page_choices(), **d}.items() if v is not None})
    return jsonify(ok=True)


@app.get("/")
def index():
    code = language.choose()
    names = [{"id": i, "name": language.region(i, n)} for i, n in enumerate(regions.NAMES) if n]
    licence = (HERE / "LICENSE").read_text("utf-8")
    return render_template("index.html", regions=names, categories=codex.CATEGORIES, services=carriers.SERVICES, about=config, licence=licence, t=language.html, languages=language.NAMES,
                           theme=themes.chosen(), colours=themes.custom(), coffee_name=random.choice(COFFEES),
                           start={"token": TOKEN, "saved": page_choices(), **language.details(code)})


@app.get("/<any('logo.svg', 'langforge.png'):name>")
def picture(name):
    return send_from_directory(HERE / "assets", name)


@app.get("/api/state")
def state():
    """Cheap to poll: tells the page when you've jumped or scanned something new."""
    fid, me, everyone = commander()
    if not fid:
        return jsonify(commander=None, problem=t("error_journals"), map=location_map.status())
    items = codex.load_reference()
    region = regions.find_region(*me["pos"]) if me["pos"] else 0
    here = progress.found(fid, me, items, region) if region else set()
    names = sorted(((f, m["name"]) for f, m in everyone.items()), key=lambda c: c[1].lower())
    return jsonify(id=fid, commander=me["name"], system=me["system"], pos=me["pos"], region=region,
                   found=[len(progress.found(fid, me, items)), len(here)], jump_range=me["jump_range"],
                   commanders=[{"id": f, "name": n} for f, n in names],
                   following=config.settings()["commander"] not in everyone, map=location_map.status(),
                   update=updates.available())


@app.get("/api/missing")
def missing():
    pos, region, items, found, wanted = context()
    radius = search_radius()
    near = set(location_map.index.within(wanted, pos, radius))
    store.ensure(near)
    rows, elsewhere = [], []
    for i in wanted:
        if i in near and i not in store.data:
            continue  # still downloading
        places = codex.nearest(store, i, pos, region, radius=radius) if i in near else []
        if places:
            rows.append({**items[i], **places[0]})
        else:
            elsewhere.append(items[i]["name"])
    rows.sort(key=lambda r: r["distance"])
    fid, me, _ = commander()
    by_hand = progress.marked(fid, region) & set(items) - progress.recorded(fid, me, items, region)
    marked = sorted(({"id": i, "name": items[i]["name"]} for i in by_hand), key=lambda m: m["name"])
    return jsonify(rows=rows, marked=marked, elsewhere=sorted(elsewhere), **overview(items, found, wanted),
                   progress=store.progress(near))


@app.get("/api/item/<int:entryid>")
def item(entryid):
    pos, region, *_ = context()
    return jsonify(places=codex.nearest(store, entryid, pos, region, 8, search_radius()))


@app.post("/api/mark")
def mark():
    """Count an item as scanned, or stop counting it. Takes {id, region, on}."""
    fid, *_ = commander()
    try:
        d = request.get_json()
        entryid, region, on = int(d["id"]), int(d["region"]), bool(d["on"])
    except (KeyError, TypeError, ValueError):
        raise UserError("error_item")
    if not fid or entryid not in codex.load_reference() or not 0 <= region < len(regions.NAMES):
        raise UserError("error_item")
    progress.mark(fid, entryid, region, on)
    return jsonify(ok=True)


@app.get("/api/stops")
def stops():
    pos, region, items, found, wanted = context()
    radius = search_radius()
    genus = request.args.get("genus")
    near = location_map.index.within(wanted, pos, radius)
    store.ensure(near)
    need = {i for i in near if items[i]["genus"] == genus} if genus else None
    result = codex.best_stops(store, near, pos, region, radius, need=need)
    for s in result:
        s["items"] = sorted(items[i]["name"] for i in s["items"])
    return jsonify(stops=result, **overview(items, found, wanted), progress=store.progress(near))


@app.get("/api/overview")
def show_overview():
    """For the Route tab, which has no list of its own until a route is plotted."""
    _, _, *entries = context()
    return jsonify(overview(*entries))


@app.get("/api/scanned")
def scanned():
    """Entry ids already scanned, used to tick items off a plotted route."""
    *_, found, _ = context()
    return jsonify(found=sorted(found))


@app.get("/api/route")
def route():
    """The planned route, or just the download progress if some locations are still on their way."""
    pos, region, items, _, wanted = context()
    genus = request.args.get("genus")
    if genus:
        wanted = [i for i in wanted if items[i]["genus"] == genus]
    percent = number("percent", 5, 0, 200)
    max_stops = int(number("max_stops", 0, 0, 1000)) or None
    dest = find_system(request.args.get("dest", ""))
    if math.dist(pos, dest["pos"]) < 1:
        raise UserError("error_there")
    wanted = location_map.index.along(wanted, pos, dest["pos"], percent)
    store.ensure(wanted)
    p = store.progress(wanted)
    if p["ready"] + p["failed"] < p["total"]:
        return jsonify(progress=p)
    result = planner.plan(store, wanted, pos, dest["pos"], percent, region, max_stops)
    for s in result["stops"]:
        s["items"] = sorted(({"id": i, "name": items[i]["name"]} for i in s["items"]), key=lambda i: i["name"])
    return jsonify(**result, dest=dest, region_scope=region, percent=percent, progress=p)


@app.post("/api/bodies")
def find_bodies():
    """Which bodies hold these items? Takes [{id64, system, items: [name, ...]}]."""
    try:
        wanted = [(str(int(s["id64"])), str(s["system"]), [str(i) for i in s["items"]])
                  for s in request.get_json()[:20]]
    except (KeyError, TypeError, ValueError):
        raise UserError("error_bodies")
    return jsonify(body_store.lookup(wanted))


# --- Fleet Carriers ---
def carrier_filters(chosen):
    """Takes {landing, seen: days or 0, services: "Name,Name"}."""
    try:
        landing, days = chosen.get("landing", "open"), int(chosen.get("seen", 30))
        services = [s for s in str(chosen.get("services", "")).split(",") if s]
    except (TypeError, ValueError):
        raise UserError("error_carrier_filters")
    if landing not in carriers.LANDING or not 0 <= days <= 3650 or not set(services) <= set(carriers.SERVICES):
        raise UserError("error_carrier_filters")
    return {"landing": landing, "days": days, "services": services}


def ask_spansh(question, *args, **kw):
    try:
        return question(*args, **kw)
    except (OSError, ValueError) as e:
        log.warning(f"Couldn't look up carriers: {e}")
        raise UserError("error_carriers", error=e)


@app.get("/api/carriers")
def nearest_carriers():
    fid, me, _ = commander()
    if not fid:
        raise UserError("error_journals")
    return jsonify(carriers=ask_spansh(carriers.search, position(me), **carrier_filters(request.args)))


@app.post("/api/carriers/route")
def carriers_on_route():
    """One suggestion, or null, for each leg. Takes {points: [[x, y, z], ...], skip: [id, ...], and the filters}."""
    d = request.get_json()
    try:
        points = [[float(x), float(y), float(z)] for x, y, z in d["points"]]
        skip = {str(i) for i in d.get("skip", [])}
    except (KeyError, TypeError, ValueError):
        raise UserError("error_position")
    if not 2 <= len(points) <= 2000 or not all(abs(v) < 1e6 for p in points for v in p):
        raise UserError("error_position")
    return jsonify(offers=ask_spansh(carriers.along, points, skip, **carrier_filters(d)))


@app.post("/api/carriers/check")
def check_carriers():
    """Where these carriers were last reported. Takes {ids: [id, ...]}."""
    try:
        ids = [str(int(i)) for i in request.get_json()["ids"]][:100]
    except (KeyError, TypeError, ValueError):
        raise UserError("error_carrier_filters")
    return jsonify(carriers=ask_spansh(carriers.latest, ids))


# --- Settings ---
def settings_details():
    survey = config.srvsurvey_dir()
    return {"journals": [{"path": str(d), "source": source, "files": sum(1 for _ in d.glob(config.JOURNALS))}
                         for d, source in config.journal_dirs()],
            "srvsurvey": str(survey) if survey else None, "srvsurvey_chosen": config.settings()["srvsurvey_dir"],
            "check_updates": config.settings()["check_updates"],
            "language": config.settings()["language"], "data": str(config.DATA_DIR), "theme": themes.chosen(),
            "hud": config.settings()["hud"], "colours": themes.custom(), "hud_in_game": themes.from_game() is not None}


@app.get("/api/settings")
def get_settings():
    return jsonify(settings_details())


@app.post("/api/settings")
def change_settings():
    """Takes any of {commander, add_journals, remove_journals, srvsurvey_dir, check_updates, language, theme, hud}."""
    d = request.get_json()
    if not isinstance(d, dict) or not all(isinstance(v, str) for v in d.values()):
        raise UserError("error_settings")
    d = {k: v.strip().strip('"') for k, v in d.items()}
    folders = config.settings()["journal_dirs"]
    if "commander" in d:
        config.change_settings(commander=d["commander"])
    if d.get("check_updates") in ("on", "off"):
        config.change_settings(check_updates=d["check_updates"])
    if d.get("language") in ("", *language.NAMES):
        config.change_settings(language=d["language"])
    if d.get("hud"):
        numbers = None if d["hud"] in ("game", "standard") else themes.parse(d["hud"])
        if numbers is None and d["hud"] not in ("game", "standard"):
            raise UserError("error_hud")
        config.change_settings(hud=" ".join(f"{n:g}" for n in numbers) if numbers else d["hud"])
    if d.get("theme") in themes.THEMES:
        config.change_settings(theme=d["theme"])
        theme_changed()
    if "add_journals" in d:
        if not config.has_journals(d["add_journals"]):
            raise UserError("error_no_journals")
        if d["add_journals"] not in folders:
            config.change_settings(journal_dirs=[*folders, d["add_journals"]])
    if "remove_journals" in d:
        config.change_settings(journal_dirs=[f for f in folders if f != d["remove_journals"]])
    if "srvsurvey_dir" in d:
        if d["srvsurvey_dir"] and not any(Path(d["srvsurvey_dir"]).glob("*-codex.json")):
            raise UserError("error_srvsurvey")
        config.change_settings(srvsurvey_dir=d["srvsurvey_dir"])
    return jsonify(settings_details())


def theme_changed():
    """The Windows app replaces this, to match its title bar."""


def choose_folder(title):
    """Used when the page is in a browser. The Windows app replaces this with its own."""
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        return filedialog.askdirectory(parent=root, title=title, mustexist=True) or ""
    finally:
        root.destroy()


browsing = threading.Lock()


@app.post("/api/browse")
def browse():
    """Show Windows' folder chooser. A web page can't find out a folder's location by itself."""
    title = str(request.get_json().get("title", ""))
    if not browsing.acquire(blocking=False):
        raise UserError("error_browsing")
    try:
        return jsonify(path=choose_folder(title))
    except (ImportError, RuntimeError) as e:
        raise UserError("error_browse", error=e)
    finally:
        browsing.release()


@app.post("/api/logs")
def open_logs():
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    os.startfile(config.LOG_DIR)
    return jsonify(ok=True)


@app.post("/api/map/refresh")
def refresh_map():
    location_map.start()
    return jsonify(location_map.status())


@app.post("/api/refresh")
def refresh():
    """Fetch locations again as they're needed, rather than all at once."""
    store.refresh()
    body_store.refresh()
    carriers.refresh()
    return jsonify(ok=True)


@lru_cache(200)  # plotting asks repeatedly while locations download
def find_system(q):
    """Look a system name up on Spansh."""
    q = q.strip()
    if not q:
        raise UserError("error_no_name")
    url = f"{config.SPANSH_SYSTEMS_URL}?{urllib.parse.urlencode({'q': q})}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as r:
            matches = json.load(r).get("min_max", [])
    except (OSError, ValueError) as e:
        raise UserError("error_spansh", error=e)
    for m in matches:
        if m["name"].lower() == q.lower():
            pos = [m["x"], m["y"], m["z"]]
            return {"system": m["name"], "id64": str(m["id64"]), "pos": pos, "region": regions.find_region(*pos)}
    hint = ", ".join(m["name"] for m in matches[:4])
    raise UserError("error_unknown_hint" if hint else "error_unknown", name=q, hint=hint)


@app.get("/api/system")
def system():
    return jsonify(find_system(request.args.get("q", "")))


if __name__ == "__main__":
    # For development: the page in a browser. desktop.py is the Windows app.
    config.start_logging()
    url = f"http://127.0.0.1:{config.PORT}"
    print(f"Codex Finder is running at {url}  (Ctrl+C to stop)")
    location_map.keep_fresh()
    updates.keep_checking()
    threading.Timer(1, webbrowser.open, [url]).start()
    app.run(host="127.0.0.1", port=config.PORT, threaded=True)
