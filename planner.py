"""Plans a route to a destination that picks up as many missing biologicals as the detour allows.

Finding the perfect route is impractical (it's a relative of the travelling salesman
problem), so this builds a good one:
  1. Start with a straight line and keep inserting whichever system gives the most new
     items for the least extra distance, until the allowance is used up.
  2. Reorder stops to shorten the route, drop any that became pointless, and refill.
  3. Repeatedly tear out a stretch and rebuild it, keeping the result if it's better.
"""
import random
import time

import numpy as np

import codex

# (how strongly to favour systems with several items, fixed cost of a stop as a share of the trip)
STYLES = [(1.0, 0.001), (1.0, 0.005), (1.5, 0.002), (2.0, 0.005)]
REBUILDS = 60
MAX_SECONDS = 6  # stop looking for improvements after this long
# Popular items are reported thousands of times. For each item, only the most promising
# systems in each section of the trip are considered, which keeps planning quick.
SECTIONS, PER_SECTION = 60, 6


class _Map:
    """Every system that could possibly fit within the allowance."""

    def __init__(self, store, entryids, start, end, region, budget):
        self.start, self.end = np.asarray(start, float), np.asarray(end, float)
        ids, pos, names, regs, items = [], [], [], [], []
        for n, i in enumerate(entryids):
            d = store.data.get(i, codex.EMPTY)
            reach = self._dist(d["pos"], self.start) + self._dist(d["pos"], self.end)
            ok = reach <= budget + 1e-6
            if region:
                ok &= d["region"] == region
            if ok.any():
                ids.append(d["id64"][ok])
                pos.append(d["pos"][ok])
                names.extend(d["name"][ok].tolist())
                regs.append(d["region"][ok])
                items.append(np.full(ok.sum(), n))
        self.n_items = len(entryids)
        if not ids:
            self.id64 = np.empty(0, np.int64)
            return
        ids, items = np.concatenate(ids), np.concatenate(items)
        self.id64, first, where = np.unique(ids, return_index=True, return_inverse=True)
        self.pos = np.concatenate(pos)[first]
        self.names = [names[k].decode("utf-8") for k in first]
        self.region = np.concatenate(regs)[first]
        self.items_at = [set() for _ in self.id64]
        for s, i in zip(where.ravel().tolist(), items.tolist()):
            self.items_at[s].add(i)
        self.systems_with = [[] for _ in entryids]
        for s, here in enumerate(self.items_at):
            for i in here:
                self.systems_with[i].append(s)
        self.systems_with = [np.array(s, int) for s in self.systems_with]
        self._cache = {}
        self._thin_out()

    def _thin_out(self):
        line = self.end - self.start
        along = ((self.pos - self.start) @ line) / max(float(line @ line), 1e-9)
        section = np.clip(along * SECTIONS, -SECTIONS, 2 * SECTIONS).astype(int)
        extra = self._dist(self.pos, self.start) + self._dist(self.pos, self.end) - np.sqrt(line @ line)
        worth = extra / np.array([len(i) for i in self.items_at]) ** 2
        keep = np.zeros(len(self.id64), bool)
        for s in self.systems_with:
            s = s[np.lexsort((worth[s], section[s]))]
            starts = np.flatnonzero(np.r_[True, np.diff(section[s]) != 0]) if len(s) else s
            rank = np.arange(len(s)) - np.repeat(starts, np.diff(np.r_[starts, len(s)]))
            keep[s[rank < PER_SECTION]] = True
        kept = np.flatnonzero(keep)
        new = np.full(len(keep), -1)
        new[kept] = np.arange(len(kept))
        self.id64, self.pos, self.region = self.id64[kept], self.pos[kept], self.region[kept]
        self.names = [self.names[k] for k in kept]
        self.items_at = [self.items_at[k] for k in kept]
        self.systems_with = [new[s][new[s] >= 0] for s in self.systems_with]

    @staticmethod
    def _dist(points, p):
        return np.sqrt(((points - p) ** 2).sum(axis=1))

    def point(self, s):
        return self.start if s == -1 else self.end if s == -2 else self.pos[s]

    def dist_to(self, s):
        """Distance from every system to stop s (-1 is the start, -2 the destination)."""
        if s not in self._cache:
            if len(self._cache) > 600:
                self._cache.clear()
            self._cache[s] = self._dist(self.pos, self.point(s))
        return self._cache[s]

    def length(self, route):
        pts = np.array([self.point(s) for s in route])
        return float(np.sqrt((np.diff(pts, axis=0) ** 2).sum(axis=1)).sum())


def _covered(m, route):
    return set().union(*(m.items_at[s] for s in route[1:-1]))


def _fill(m, route, budget, max_stops, power, stop_cost):
    """Insert the best-value stops until nothing else fits."""
    route = list(route)
    gain = np.array([len(i) for i in m.items_at], float)
    done = set()

    def collect(s):
        for i in m.items_at[s] - done:
            gain[m.systems_with[i]] -= 1
            done.add(i)

    def detour(a, b):
        gap = float(np.linalg.norm(m.point(a) - m.point(b)))
        return np.maximum(m.dist_to(a) + m.dist_to(b) - gap, 0)

    for s in route[1:-1]:
        collect(s)
    left = budget - m.length(route)
    # For each system: the cheapest detour to visit it, and the stop it would follow
    best = np.full(len(gain), np.inf)
    after = np.full(len(gain), -9)

    def consider(a, b, only=slice(None)):
        extra = detour(a, b)[only]
        better = extra < best[only]
        rows = np.flatnonzero(better) if isinstance(only, slice) else only[better]
        best[rows], after[rows] = extra[better], a

    for a, b in zip(route, route[1:]):
        consider(a, b)
    while len(route) - 2 < max_stops:
        score = np.where((best <= left + 1e-6) & (gain > 0), np.maximum(gain, 0) ** power / (best + stop_cost), 0)
        s = int(score.argmax())
        if score[s] <= 0:
            break
        a = int(after[s])
        k = route.index(a) + 1
        b = route[k]
        route.insert(k, s)
        left -= best[s]
        collect(s)
        # The leg a-b is gone: anything relying on it needs checking against every leg
        lost = np.flatnonzero((after == a) & (gain > 0))
        best[after == a] = np.inf
        consider(a, s)
        consider(s, b)
        for c, d in zip(route, route[1:]):
            if c not in (a, s) and len(lost):
                consider(c, d, lost)
    return route


def _shorten(m, route):
    """2-opt plus moving single stops, until neither helps. The ends stay put."""
    route = list(route)
    pts = np.array([m.point(s) for s in route])
    n = len(route)
    if n < 4:
        return route
    dist = np.sqrt(((pts[:, None] - pts[None]) ** 2).sum(axis=2))
    order = np.arange(n)
    improved = True
    while improved:
        improved = False
        for i in range(1, n - 2):  # reverse order[i..j]
            a, b = order[i - 1], order[i]
            c, d = order[i + 1:n - 1], order[i + 2:]
            change = dist[a, c] + dist[b, d] - dist[a, b] - dist[c, d]
            k = int(change.argmin())
            if change[k] < -1e-6:
                j = i + 1 + k
                order[i:j + 1] = order[i:j + 1][::-1].copy()
                improved = True
        for i in range(1, n - 1):  # move one stop elsewhere
            s, rest = order[i], np.delete(order, i)
            saved = dist[order[i - 1], s] + dist[s, order[i + 1]] - dist[order[i - 1], order[i + 1]]
            cost = dist[rest[:-1], s] + dist[s, rest[1:]] - dist[rest[:-1], rest[1:]]
            k = int(cost.argmin())
            if cost[k] < saved - 1e-6:
                order = np.insert(rest, k + 1, s)
                improved = True
    return [route[k] for k in order]


def _prune(m, route):
    """Drop stops whose items are all available at other stops, costliest first."""
    route = list(route)
    while True:
        count = {}
        for s in route[1:-1]:
            for i in m.items_at[s]:
                count[i] = count.get(i, 0) + 1
        spare = [k for k in range(1, len(route) - 1) if all(count[i] > 1 for i in m.items_at[route[k]])]
        if not spare:
            return route
        full = m.length(route)
        del route[max(spare, key=lambda k: full - m.length(route[:k] + route[k + 1:]))]


def _polish(m, route, budget, max_stops, power, stop_cost):
    value = _value(m, route)
    for _ in range(6):
        route = _fill(m, _prune(m, _shorten(m, route)), budget, max_stops, power, stop_cost)
        new = _value(m, route)
        if new <= value:
            break
        value = new
    return _prune(m, _shorten(m, route))


def _value(m, route):
    """Most items wins; then the shorter route."""
    return len(_covered(m, route)), -round(m.length(route), 3)


def plan(store, entryids, start, end, percent, region=0, max_stops=None):
    """Returns {direct, length, stops: [{system, id64, pos, leg, region, items}]}.

    A stop's items are only those not already available at an earlier stop.
    """
    direct = float(np.linalg.norm(np.asarray(start, float) - np.asarray(end, float)))
    budget = direct * (1 + percent / 100)
    m = _Map(store, entryids, start, end, region, budget)
    route = [-1, -2]
    if len(m.id64):
        began = time.monotonic()
        max_stops = max_stops or len(entryids)
        styles = [(p, c * direct) for p, c in STYLES]
        if max_stops < len(entryids):
            styles.append((4.0, 0.005 * direct))  # few stops, so make each one count
        route = max((_polish(m, _fill(m, route, budget, max_stops, *s), budget, max_stops, *s) for s in styles),
                    key=lambda r: _value(m, r))
        rng = random.Random(1)  # fixed, so the same question gets the same answer
        for _ in range(REBUILDS if len(route) > 3 else 0):
            if time.monotonic() - began > MAX_SECONDS:
                break
            size = rng.randint(1, max(1, min(12, (len(route) - 2) // 2)))
            k = rng.randint(1, len(route) - 1 - size)
            style = rng.choice(styles)
            trial = _shorten(m, _fill(m, route[:k] + route[k + size:], budget, max_stops, *style))
            trial = _prune(m, _fill(m, trial, budget, max_stops, *style))
            if _value(m, trial) > _value(m, route):
                route = _shorten(m, trial)
    stops, done, here = [], set(), m.start
    for s in route[1:-1]:
        p = m.pos[s]
        stops.append({"system": m.names[s], "id64": str(m.id64[s]), "pos": p.tolist(),
                      "region": int(m.region[s]), "leg": round(float(np.linalg.norm(p - here)), 2),
                      "items": [entryids[i] for i in m.items_at[s] - done]})
        done |= m.items_at[s]
        here = p
    return {"direct": round(direct, 2), "length": round(m.length(route), 2),
            "last_leg": round(float(np.linalg.norm(m.end - here)), 2), "stops": stops}
