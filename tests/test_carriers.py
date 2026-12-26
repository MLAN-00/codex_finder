import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("CODEX_DATA_DIR", tempfile.mkdtemp(prefix="codex-tests-"))  # never touch real settings
sys.path.insert(0, str(Path(__file__).parent.parent))
import app
import carriers


def record(n, x, access="All", seen="2026-12-20T10:00:00Z", services=("Dock", "Refuel"), **more):
    """A carrier as Spansh describes it."""
    return {"market_id": n, "name": f"AAA-{n}", "carrier_name": None, "system_name": f"S{x}", "system_id64": n, "system_x": x,
            "system_y": 0, "system_z": 0, "distance_to_arrival": 5.5, "carrier_docking_access": access, "updated_at": seen,
            "services": [{"name": s} for s in services], **more}


class Case(unittest.TestCase):
    def setUp(self):
        carriers.refresh()
        self.records, self.asked = [], []
        for target, name, value in ((carriers, "_ask", self.ask), (app, "commander", lambda: ("F0", {"pos": [0, 0, 0]}, {}))):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.client = app.app.test_client()
        self.client.environ_base["HTTP_X_CODEX_TOKEN"] = app.TOKEN

    def ask(self, filters, size, pos=(0, 0, 0)):
        """Stands in for Spansh: nearest first."""
        self.asked.append((filters, size))
        found = [c for c in map(carriers._carrier, self.records) if c]
        return sorted(found, key=lambda c: abs(c["pos"][0] - pos[0]))[:size]


class SearchTests(Case):
    def test_details(self):
        self.records = [record(1, 30, "Squadron Friends", carrier_name="Rest Stop", services=("Dock", "Vista Genomics", "Refuel")), {"name": "broken"}]
        self.assertEqual(carriers.search([0, 0, 0], "any"), [
            {"id": "1", "callsign": "AAA-1", "title": "Rest Stop", "system": "S30", "id64": "1", "pos": [30, 0, 0], "arrival": 5.5,
             "landing": "squadron_friends", "services": ["Refuel", "Vista Genomics"], "seen": "2026-12-20T10:00:00Z", "distance": 30}])

    def test_landing(self):
        self.records = [record(n, n, a) for n, a in enumerate(("None", None, "All", "Friends"), 1)]
        got = {who: [c["id"] for c in carriers.search([0, 0, 0], who)] for who in carriers.LANDING}
        self.assertEqual(got, {"open": ["3"], "unknown": ["2", "3"], "any": ["1", "2", "3", "4"]})

    def test_what_spansh_is_asked(self):
        carriers.search([0, 0, 0], days=0, landing="any")
        carriers.search([0, 0, 0], services=["Refuel"])
        self.assertEqual(self.asked[0][0], {})
        self.assertEqual(set(self.asked[1][0]), {"services", "updated_at", "carrier_docking_access"})
        self.assertEqual(self.asked[1][0]["services"], [{"name": "Refuel"}])

    def test_answers_are_reused_for_a_while(self):
        for _ in range(2):
            carriers.search([1, 2, 3])
        self.assertEqual(len(self.asked), 1)
        with mock.patch.object(carriers.time, "time", lambda: 9e9 + carriers.KEEP):
            carriers.search([1, 2, 3])
        carriers.refresh()
        carriers.search([1, 2, 3])
        self.assertEqual(len(self.asked), 3)


class RouteTests(Case):
    POINTS = [[0, 0, 0], [1000, 0, 0], [2000, 100, 0]]

    def ids(self, points=POINTS, **kw):
        return [c and c["id"] for c in carriers.along(points, **kw)]

    def test_least_detour_on_each_leg(self):
        self.records = [record(1, 500), record(2, 500, system_y=50), record(3, 1500, system_y=50)]
        self.assertEqual(self.ids(), ["1", "3"])
        self.assertEqual(self.ids(skip={"1"}), ["2", "3"])

    def test_far_ones_are_not_offered(self):
        self.records = [record(1, 500, system_y=900)]
        self.assertEqual(self.ids(), [None, None])
        self.records = []
        carriers.refresh()
        self.assertEqual(self.ids(), [None, None])

    def test_never_offered_twice(self):
        self.records = [record(1, 1000)]  # at the stop itself, so on both legs
        self.assertEqual(sorted(map(str, self.ids())), ["1", "None"])

    def test_most_recently_seen_wins_a_tie(self):
        self.records = [record(1, 500), record(2, 500, seen="2026-12-25T10:00:00Z")]
        self.assertEqual(self.ids(self.POINTS[:2]), ["2"])

    def test_few_requests_however_long(self):
        self.ids([[0, 0, 0], [60000, 0, 0]])
        self.assertEqual(len(self.asked), carriers.SEARCHES)

    def test_going_nowhere(self):
        self.records = [record(1, 0)]
        self.assertEqual(self.ids([[0, 0, 0], [0, 0, 0]]), ["1"])


class ApiTests(Case):
    def test_nearest(self):
        self.records = [record(1, 30), record(2, 10)]
        got = self.client.get("/api/carriers?x=0&y=0&z=0&landing=open&seen=30&services=Refuel").get_json()
        self.assertEqual([c["id"] for c in got["carriers"]], ["2", "1"])

    def test_route_and_check(self):
        self.records = [record(1, 500)]
        got = self.client.post("/api/carriers/route", json={"points": RouteTests.POINTS, "landing": "open", "seen": "30", "services": ""}).get_json()
        self.assertEqual([c and c["system"] for c in got["offers"]], ["S500", None])
        self.records = [record(1, 700, "None")]
        now = self.client.post("/api/carriers/check", json={"ids": ["1"]}).get_json()["carriers"]["1"]
        self.assertEqual((now["system"], now["landing"]), ("S700", "none"))

    def test_bad_requests(self):
        for q in ("landing=maybe", "seen=x", "seen=-1", "services=Pizza"):
            self.assertEqual(self.client.get("/api/carriers?" + q).status_code, 400, q)
        for points in ([], [[0, 0, 0]], [[0, 0], [1, 1]], [[0, 0, "x"], [0, 0, 0]], [[0, 0, float("nan")], [0, 0, 0]]):
            self.assertEqual(self.client.post("/api/carriers/route", json={"points": points}).status_code, 400, points)
        for body in ({}, {"ids": ["x"]}, []):
            self.assertEqual(self.client.post("/api/carriers/check", json=body).status_code, 400, body)

    def test_spansh_out_of_reach(self):
        with mock.patch.object(carriers, "_ask", side_effect=OSError("offline")), self.assertLogs("codexfinder"):
            reply = self.client.get("/api/carriers")
        self.assertEqual(reply.status_code, 400)
        self.assertIn("offline", reply.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
