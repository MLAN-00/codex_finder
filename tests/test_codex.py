import gzip
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["CODEX_DATA_DIR"] = tempfile.mkdtemp(prefix="codex-tests-")  # never touch real settings
sys.path.insert(0, str(Path(__file__).parent.parent))
import app
import bodies
import codex
import nearby
import planner
import progress
import regions
import updates

# Real rows from Canonn's file for Croceum Anemone, plus a repeat and a broken line
SAMPLE = """Byua Euq EG-Y e41,-1265.18750,39.81250,5540.09375,2100402,177370826188,18,18
HD 110137,498.12500,1062.53125,267.15625,2100402,1323353284,18,18
HIP 18120,345.75000,-435.71875,-125.50000,2100402,18498954412,18,18
HIP 18120,345.75000,-435.71875,-125.50000,2100402,18498954412,18,18
broken,line"""


class FakeStore:
    candidates = codex.LocationStore.candidates

    def __init__(self, **data):
        self.data = {int(k[1:]): codex.parse_dump(v) for k, v in data.items()}


class ApiTests(unittest.TestCase):
    """Only files with something in range, or along the route, may be requested."""

    def setUp(self):
        items = {i: {"id": i, "name": f"Thing {i}", "genus": "Thing", "reward": 0} for i in (1, 2)}
        self.store = FakeStore(_1="Near,10,0,0,1,11,18,18", _2="Far,9000,0,3000,2,22,18,18")
        self.store.ensure = lambda ids: self.asked.update(ids)
        self.store.progress = lambda ids: {"total": len(ids), "ready": len(ids), "pending": 0, "failed": 0}
        self.asked = set()
        index = make_index({i: d["pos"] for i, d in self.store.data.items()})
        dest = {"system": "End", "id64": "9", "pos": [5000.0, 0, 0], "region": 18}
        for target, name, value in (
                (app, "store", self.store), (app.location_map, "index", index),
                (app, "find_system", lambda q: dest), (app, "commander", lambda: ("F0", {"pos": [0, 0, 0]}, {})),
                (codex, "load_reference", lambda: items), (progress, "found", lambda *a: set()), (progress, "recorded", lambda *a: set())):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.client = app.app.test_client()
        self.client.environ_base["HTTP_X_CODEX_TOKEN"] = app.TOKEN

    def test_missing(self):
        got = self.client.get("/api/missing?radius=500").get_json()
        self.assertEqual(([r["system"] for r in got["rows"]], got["elsewhere"], self.asked), (["Near"], ["Thing 2"], {1}))
        self.assertEqual(len(self.client.get("/api/missing?radius=20000").get_json()["rows"]), 2)

    def test_stops(self):
        self.assertEqual(self.client.get("/api/stops?radius=500").status_code, 200)
        self.assertEqual(self.asked, {1})

    def test_route(self):
        got = self.client.get("/api/route?dest=End&percent=5").get_json()
        self.assertEqual(([s["system"] for s in got["stops"]], self.asked), (["Near"], {1}))

    def test_route_waits_for_downloads(self):
        self.store.progress = lambda ids: {"total": 1, "ready": 0, "pending": 1, "failed": 0}
        self.assertNotIn("stops", self.client.get("/api/route?dest=End").get_json())


def make_index(positions):
    return nearby.Index({i: (nearby.to_cells(p), 0, 0) for i, p in positions.items()})


class DownloadTests(unittest.TestCase):
    def test_unchanged_files_are_kept(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        asked = []

        def fetch(entryid, etag=""):
            asked.append(etag)
            return (None, etag) if etag == '"a"' else (codex.parse_dump(SAMPLE), '"a"')

        with mock.patch.object(codex.config, "CACHE_DIR", Path(folder.name)), mock.patch.object(codex, "fetch", fetch):
            store = codex.LocationStore()
            store._download(1)
            path = store._path(1)
            os.utime(path, (1, 1))
            store._download(1)
            self.assertGreater(path.stat().st_mtime, 1)
            store = codex.LocationStore()  # nothing loaded yet, so it must ask for the whole file
            store._download(1)
        self.assertEqual(asked, ["", '"a"', ""])
        self.assertEqual(len(store.data[1]["name"]), 3)


class UpdateTests(unittest.TestCase):
    def test_newest(self):
        def releases(*tags):
            return [{"tag_name": t, "prerelease": "-" in t} for t in tags]
        version = lambda found: found and found["version"]
        self.assertIsNone(updates.newest(releases("v0.9.0", "v0.8.0", "nonsense"), "0.9.0"))
        self.assertEqual(version(updates.newest(releases("v0.9.0", "v0.10.0-beta", "v0.9.1"), "0.9.0")), "0.10.0")
        self.assertEqual(version(updates.newest(releases("v2.0.0-beta", "v1.1"), "1.0.0")), "1.1.0")
        self.assertIsNone(updates.newest([{"tag_name": "v3.0.0", "draft": True}], "1.0.0"))


class NearbyTests(unittest.TestCase):
    index = make_index({1: [[-10, 0, 0], [30000, 0, 0]], 2: [[5000, 0, 3000]], 3: np.empty((0, 3))})

    def test_within(self):
        self.assertEqual(self.index.within([1, 2, 3], [0, 0, 0], 100), [1])
        self.assertEqual(self.index.within([1, 2, 3], [0, 0, 0], 6000), [1, 2])
        self.assertEqual(self.index.within([2], [0, 0, 0], 6000), [2])

    def test_along_follows_the_detour_allowance(self):
        self.assertEqual(self.index.along([1, 2, 3], [100, 0, 0], [10000, 0, 0], 0), [])
        self.assertEqual(self.index.along([1, 2, 3], [100, 0, 0], [10000, 0, 0], 5), [1])
        self.assertEqual(self.index.along([1, 2, 3], [100, 0, 0], [10000, 0, 0], 20), [1, 2])

    def test_items_newer_than_the_index_are_kept(self):
        self.assertEqual(self.index.within([3, 99], [0, 0, 0], 1), [99])

    def test_never_skips_a_location_in_range(self):
        points = np.random.default_rng(1).uniform(-3000, 3000, (300, 3))
        index, a, b = make_index({n: p[None] for n, p in enumerate(points)}), np.array([100.0, -50, 700]), np.array([2000.0, 0, -900])
        near = set(index.within(range(300), a, 1500))
        self.assertLessEqual({n for n, p in enumerate(points) if np.linalg.norm(p - a) <= 1500}, near)
        near = set(index.along(range(300), a, b, 10))
        trip = 1.1 * np.linalg.norm(a - b)
        self.assertLessEqual(
            {n for n, p in enumerate(points) if np.linalg.norm(p - a) + np.linalg.norm(p - b) <= trip}, near)


class MapRefreshTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "map.npz")
        self.files, self.sent = {}, 0
        patch = mock.patch.object(nearby, "_get", self.get)
        patch.start()
        self.addCleanup(patch.stop)
        self.rows = [f"System {n},{n * 300}.0,0.0,50.0,1,{n + 1},18,18\n".encode() for n in range(40)]

    def get(self, entryid, start=0):
        """Stands in for Canonn's server."""
        raw = self.files[entryid]
        if isinstance(raw, Exception):
            raise raw
        whole = start == 0 or start >= len(raw)
        raw = raw if whole else raw[start:]
        self.sent += len(raw)
        return whole, raw

    def keeper(self):
        return nearby.MapKeeper(self.path, self.path)

    def assertMatches(self, keeper):
        for i, raw in self.files.items():
            expected = nearby.to_cells(codex.drop_bad_positions(codex.parse_dump(raw.decode()))["pos"])
            np.testing.assert_array_equal(keeper.index.entries[i][0], expected)

    def test_only_additions_are_downloaded(self):
        self.files = {1: b"".join(self.rows[:30]), 2: self.rows[0], 3: b""}
        keeper = self.keeper()
        keeper.update([1, 2, 3])
        self.assertMatches(keeper)
        self.files.update({1: b"".join(self.rows), 2: self.rows[0] + self.rows[5], 3: self.rows[7]})
        self.sent = 0
        keeper = self.keeper()  # reads back what was saved
        keeper.update([1, 2, 3])
        self.assertMatches(keeper)
        self.assertLess(self.sent, len(self.files[1]))

    def test_rewritten_files_are_read_again(self):
        self.files = {1: b"".join(self.rows[:30])}
        keeper = self.keeper()
        keeper.update([1])
        for raw in (b"".join(self.rows[5:40]), b"".join(self.rows[:3]), b""):  # reordered, shorter, gone
            self.files[1] = raw
            keeper.update([1])
            self.assertMatches(keeper)

    def test_failure_keeps_the_old_map_and_its_age(self):
        self.files = {1: self.rows[0], 2: self.rows[1]}
        keeper = self.keeper()
        keeper.update([1, 2])
        made, self.files[2] = keeper.index.made, OSError("offline")
        with self.assertRaises(OSError):
            keeper.update([1, 2])
        self.assertEqual(keeper.index.made, made)
        self.assertEqual(sorted(keeper.index.entries), [1, 2])

    def test_due_once_a_day(self):
        keeper = self.keeper()
        self.assertTrue(keeper.due())
        keeper.index.made = time.time() - 3600
        self.assertFalse(keeper.due())
        keeper.index.made = time.time() - nearby.MAX_AGE - 1
        self.assertTrue(keeper.due())
        keeper.last_try = time.time()
        self.assertFalse(keeper.due())

    def test_damaged_map_falls_back_to_the_shipped_one(self):
        make_index({1: [[0, 0, 0]]}).save(self.path)
        bad = self.path + ".bad.npz"
        Path(bad).write_bytes(b"PK not really a zip")
        self.assertEqual(list(nearby.MapKeeper(bad, self.path).index.entries), [1])


class Tests(unittest.TestCase):
    def test_nearest_stops_at_the_radius(self):
        store = FakeStore(_1=SAMPLE)
        self.assertEqual(len(codex.nearest(store, 1, [0, 0, 0], limit=8)), 3)
        self.assertEqual(len(codex.nearest(store, 1, [0, 0, 0], limit=8, radius=1300)), 2)

    def test_parse_skips_repeats_and_broken_lines(self):
        self.assertEqual(len(codex.parse_dump(SAMPLE)["name"]), 3)
        self.assertEqual(len(codex.parse_dump("")["name"]), 0)

    def test_nearest_is_sorted(self):
        places = codex.nearest(FakeStore(_1=SAMPLE), 1, [0, 0, 0], limit=5)
        self.assertEqual([p["system"] for p in places], ["HIP 18120", "HD 110137", "Byua Euq EG-Y e41"])
        self.assertAlmostEqual(places[0]["distance"], 570.24, places=1)

    def test_region_filter(self):
        self.assertEqual(codex.nearest(FakeStore(_1=SAMPLE), 1, [0, 0, 0], region=4), [])

    def test_best_stops_needs_two_items(self):
        store = FakeStore(_1=SAMPLE, _2=SAMPLE.splitlines()[1])
        stops = codex.best_stops(store, [1, 2], [0, 0, 0], radius=2000)
        self.assertEqual([s["system"] for s in stops], ["HD 110137"])

    def test_zero_coordinates_are_dropped(self):
        bad = codex.parse_dump("Oob Phlai YI-T d3-0,0,0,0,1,7725941795,18,18\nSol,0,0,0,1,10477373803,18,18")
        self.assertEqual(codex.drop_bad_positions(bad)["name"].tolist(), [b"Sol"])

    def test_route(self):
        row = "S{0},{0},{1},0,1,{2},18,18".format
        store = FakeStore(_1="\n".join([row(500, 10, 1), row(400, 300, 2)]), _2=row(200, 20, 3), _3=row(700, 400, 4))
        def go(percent, **kw):
            return planner.plan(store, [1, 2, 3], [0, 0, 0], [1000, 0, 0], percent, **kw)
        self.assertEqual(go(0)["stops"], [])
        near = go(2)
        self.assertEqual([s["system"] for s in near["stops"]], ["S200", "S500"])
        self.assertLessEqual(near["length"], 1020)
        self.assertEqual(len(go(100)["stops"]), 3)
        self.assertEqual(len(go(100, max_stops=1)["stops"]), 1)
        self.assertEqual(go(100, region=4)["stops"], [])

    def test_bodies(self):
        dump = {"system": {"bodies": [
            {"name": "Phroea A 2 g", "distanceToArrival": 3640.2, "gravity": 0.14,
             "signals": {"biology": ["Tubus Compagibus - Mauve"]}},
            {"name": "Phroea A 2 f", "signals": {"guesses": ["Bacterium Tela - Gold"]}}, {"name": "Phroea A"}]}}
        self.assertEqual(bodies.decode(gzip.compress(b'{"a": 1}')), {"a": 1})
        self.assertEqual(bodies.decode(b'{"a": 1}'), {"a": 1})
        items, details = bodies.parse_dump(dump, "Phroea")
        self.assertEqual(items, {"Tubus Compagibus - Mauve": ["A 2 g"]})
        self.assertEqual(details["A 2 g"], {"ls": 3640.2, "g": 0.14})
        reports = {"codex": [{"body": "B 4", "english_name": "X"}, {"body": "B 4", "english_name": "X"},
                             {"body": None, "english_name": "Y"}]}
        self.assertEqual(bodies.parse_reports(reports, "Phroea"), {"X": ["B 4"]})
        self.assertEqual(bodies.parse_reports({}, "Phroea"), {})

    def test_regions(self):
        self.assertEqual(regions.NAMES[regions.find_region(0, 0, 0)], "Inner Orion Spur")
        self.assertEqual(regions.find_region(1e6, 0, 0), 0)


if __name__ == "__main__":
    unittest.main()
