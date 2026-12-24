"""Codex Finder: the nearest reported location of every biological you haven't scanned."""
import json
import math
import threading
import urllib.parse
import urllib.request
import webbrowser
from functools import lru_cache

from flask import Flask, jsonify, render_template, request

import bodies
import codex
import config
import nearby
import planner
import regions
from journal import JournalWatcher

app = Flask(__name__)
app.json.sort_keys = False
journal = JournalWatcher()
store = codex.LocationStore()
location_map = nearby.MapKeeper()
body_store = bodies.BodyStore()


class UserError(Exception):
    """A problem worth showing on the page as it is."""


@app.errorhandler(UserError)
@app.errorhandler(FileNotFoundError)
def show_error(e):
    return jsonify(error=str(e)), 400


def number(name, default, low, high):
    """A numeric query parameter, kept within limits."""
    try:
        return min(max(float(request.args.get(name) or default), low), high)
    except ValueError:
        raise UserError(f"“{name}” must be a number")


def search_radius():
    return number("radius", 1000, 1, 100000)


def context():
    """Position, scope and missing entries for this request."""
    me = journal.current()
    if "fid" not in me:
        raise UserError(f"No commander found in the game journals in {config.JOURNAL_DIR}")
    try:
        pos = [float(request.args[k]) for k in "xyz"] if "x" in request.args else me.get("pos")
        region = int(request.args.get("region", 0))
    except (KeyError, ValueError):
        raise UserError("That position or region isn't valid")
    if not pos:
        raise UserError("Your current system isn't in the recent journals. Type a system name instead.")
    if not 0 <= region < len(regions.NAMES):
        raise UserError("Unknown region")
    items = codex.load_reference()
    found = codex.load_found(me["fid"], region) & set(items)
    return pos, region, items, found, [i for i in items if i not in found]


@app.get("/")
def index():
    names = [{"id": i, "name": n} for i, n in enumerate(regions.NAMES) if n]
    return render_template("index.html", regions=names)


@app.get("/api/state")
def state():
    """Cheap to poll: tells the page when you've jumped or scanned something new."""
    me = journal.current()
    if "fid" not in me:
        raise UserError(f"No commander found in the game journals in {config.JOURNAL_DIR}")
    region = regions.find_region(*me["pos"]) if "pos" in me else 0
    found = codex.load_found(me["fid"])
    here = codex.load_found(me["fid"], region) if region else set()
    return jsonify(commander=me.get("commander"), system=me.get("system"), pos=me.get("pos"),
                   region=region, found=[len(found), len(here)], jump_range=me.get("jump_range"),
                   map=location_map.status())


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
    return jsonify(rows=rows, elsewhere=sorted(elsewhere), found=len(found), total=len(items),
                   genera=sorted({items[i]["genus"] for i in wanted}), progress=store.progress(near))


@app.get("/api/item/<int:entryid>")
def item(entryid):
    pos, region, *_ = context()
    return jsonify(places=codex.nearest(store, entryid, pos, region, 8, search_radius()))


@app.get("/api/stops")
def stops():
    pos, region, items, _, wanted = context()
    radius = search_radius()
    near = location_map.index.within(wanted, pos, radius)
    store.ensure(near)
    result = codex.best_stops(store, near, pos, region, radius)
    for s in result:
        s["items"] = sorted(items[i]["name"] for i in s["items"])
    return jsonify(stops=result, progress=store.progress(near))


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
        raise UserError("You're already there. Choose a destination somewhere else.")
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
        raise UserError("That body lookup isn't valid")
    return jsonify(body_store.lookup(wanted))


@app.post("/api/map/refresh")
def refresh_map():
    location_map.start()
    return jsonify(location_map.status())


@app.post("/api/refresh")
def refresh():
    """Fetch locations again as they're needed, rather than all at once."""
    store.refresh()
    body_store.refresh()
    return jsonify(ok=True)


@lru_cache(200)  # plotting asks repeatedly while locations download
def find_system(q):
    """Look a system name up on Spansh."""
    q = q.strip()
    if not q:
        raise UserError("Type a system name")
    url = f"{config.SPANSH_SYSTEMS_URL}?{urllib.parse.urlencode({'q': q})}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as r:
            matches = json.load(r).get("min_max", [])
    except (OSError, ValueError) as e:
        raise UserError(f"Couldn't reach Spansh to look that up ({e})")
    for m in matches:
        if m["name"].lower() == q.lower():
            pos = [m["x"], m["y"], m["z"]]
            return {"system": m["name"], "id64": str(m["id64"]), "pos": pos, "region": regions.find_region(*pos)}
    hint = ", ".join(m["name"] for m in matches[:4])
    raise UserError(f"Spansh doesn't know “{q}”." + (f" Did you mean: {hint}?" if hint else ""))


@app.get("/api/system")
def system():
    return jsonify(find_system(request.args.get("q", "")))


if __name__ == "__main__":
    url = f"http://127.0.0.1:{config.PORT}"
    print(f"Codex Finder is running at {url}  (Ctrl+C to stop)")
    location_map.keep_fresh()
    threading.Timer(1, webbrowser.open, [url]).start()
    app.run(host="127.0.0.1", port=config.PORT, threaded=True)
