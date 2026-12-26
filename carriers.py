"""Finds Fleet Carriers, using Spansh's records of where commanders last reported them.

Carriers move, so every result says when it was last seen.
"""
import datetime
import json
import math
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import bodies
import config

# The services worth choosing by, as Spansh names them
SERVICES = ("Refuel", "Repair", "Restock", "Universal Cartographics", "Vista Genomics", "Outfitting", "Shipyard")
LANDING = ("open", "unknown", "any")  # open to everyone, that or not recorded, no preference
KEEP = 600  # seconds to reuse an answer for
SEARCHES, SPACING = 12, 250  # along a route: the most places to search from, and ly between them
_answers = {}  # question -> (when, carriers)


def refresh():
    _answers.clear()


def _ask(filters, size, pos=(0, 0, 0)):
    body = {"filters": {"type": {"value": ["Drake-Class Carrier"]}, **filters}, "size": size, "page": 0,
            "sort": [{"distance": {"direction": "asc"}}], "reference_coords": dict(zip("xyz", map(float, pos)))}
    req = urllib.request.Request(config.SPANSH_STATIONS_URL, json.dumps(body).encode(), {
        "User-Agent": config.USER_AGENT, "Content-Type": "application/json", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=25) as r:
        reply = bodies.decode(r.read())
    if not isinstance(reply, dict) or "results" not in reply:
        raise ValueError("unexpected reply")
    return [c for c in map(_carrier, reply["results"] or []) if c]


def _carrier(r):
    """The details used here, or None if it's missing something vital."""
    try:
        has = {s["name"] for s in r.get("services") or []}
        return {"id": str(r["market_id"]), "callsign": r["name"], "title": r.get("carrier_name") or r["name"],
                "system": r["system_name"], "id64": str(r["system_id64"]),
                "pos": [float(r[f"system_{k}"]) for k in "xyz"], "arrival": r.get("distance_to_arrival"),
                "landing": (r.get("carrier_docking_access") or "unknown").lower().replace(" ", "_"),
                "services": [s for s in SERVICES if s in has], "seen": r["updated_at"]}
    except (KeyError, TypeError, ValueError):
        return None


def search(pos, landing="open", days=30, services=(), limit=50):
    """The nearest carriers, closest first. days: how recently they must have been seen, or 0 for any time."""
    question = tuple(round(float(p), 2) for p in pos), landing, days, tuple(sorted(services)), limit
    when, found = _answers.get(question, (0, None))
    if found is None or time.time() - when > KEEP:
        filters = {}
        if services:
            filters["services"] = [{"name": s} for s in services]
        if days:
            now = datetime.datetime.now(datetime.timezone.utc)
            ends = now - datetime.timedelta(days=days), now + datetime.timedelta(days=1)
            filters["updated_at"] = {"comparison": "<=>", "value": [f"{e:%Y-%m-%dT%H:%M:%SZ}" for e in ends]}
        if landing == "open":
            filters["carrier_docking_access"] = {"value": ["All"]}
        # Spansh can't be asked for "not recorded", so ask for extra and choose from those
        found = _ask(filters, limit * 2 if landing == "unknown" else limit, pos)
        allowed = {"open": ("all",), "unknown": ("all", "unknown")}.get(landing)
        found = [c for c in found if (not allowed or c["landing"] in allowed) and set(services) <= set(c["services"])][:limit]
        if len(_answers) > 200:
            _answers.clear()
        _answers[question] = time.time(), found
    return [{**c, "distance": round(math.dist(pos, c["pos"]), 2)} for c in found]


def along(points, skip=(), **filters):
    """For each leg between these points, the carrier that adds least to the trip, or None if none is close.

    No carrier is offered twice. skip: ids of carriers already on the route.
    """
    points = np.asarray(points, float)
    starts, ends = points[:-1], points[1:]
    legs = np.linalg.norm(ends - starts, axis=1)
    total = float(legs.sum())
    travelled = np.r_[0, np.cumsum(legs)]
    n = min(max(math.ceil(total / SPACING), 1), SEARCHES)
    places = [[float(np.interp((k + 0.5) * total / n, travelled, points[:, axis])) for axis in range(3)] for k in range(n)]
    with ThreadPoolExecutor(3) as pool:  # go easy on Spansh's server
        found = {c["id"]: c for near in pool.map(lambda p: search(p, **filters), places) for c in near if c["id"] not in skip}
    offers = [None] * len(legs)
    if not found:
        return offers
    # Several are often in the same system, so the most recently seen comes first
    choices = sorted(found.values(), key=lambda c: c["seen"], reverse=True)
    at = np.array([c["pos"] for c in choices])
    extra = (np.linalg.norm(at[:, None] - starts, axis=2) + np.linalg.norm(at[:, None] - ends, axis=2) - legs).round(1)
    worth = np.argwhere(extra <= max(50, 0.05 * total))
    used = set()
    for c, leg in worth[np.argsort(extra[tuple(worth.T)], kind="stable")].tolist():
        if offers[leg] is None and c not in used:
            used.add(c)
            offers[leg] = {k: v for k, v in choices[c].items() if k != "distance"}
    return offers


def latest(ids):
    """{id: carrier} as last reported, wherever they are now. Always asks afresh."""
    return {c["id"]: c for c in _ask({"market_id": {"value": list(ids)}}, len(ids))} if ids else {}
