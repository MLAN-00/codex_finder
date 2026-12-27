import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("CODEX_DATA_DIR", tempfile.mkdtemp(prefix="codex-tests-"))  # never touch real settings
sys.path.insert(0, str(Path(__file__).parent.parent))
import app
import codex
import config
import journal
import progress
import updates

ITEMS = {1: {"id": 1, "name": "Osseus Fractus - Lime", "genus": "Osseus", "variant": "$one;", "reward": 0},
         2: {"id": 2, "name": "Osseus Fractus - Teal", "genus": "Osseus", "variant": "$two;", "reward": 0},
         3: {"id": 3, "name": "Osseus Fractus - Grey", "genus": "Osseus", "variant": "$three;", "reward": 0}}


def event(when, kind, **details):
    return json.dumps({"timestamp": when, "event": kind, **details}, separators=(",", ":"))


def login(when, fid, name, version="4.5"):
    return [event(when, "Fileheader", gameversion=version), event(when, "Commander", FID=fid, Name=name)]


def jump(when, system, x=0.0, address=5):
    return event(when, "FSDJump", StarSystem=system, StarPos=[x, 0.0, 0.0], SystemAddress=address)


def codex_entry(when, number, region=18):
    return event(when, "CodexEntry", EntryID=number, Region=f"$Codex_RegionName_{region};")


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.logs = self.root / "Saved Games" / "Frontier Developments" / "Elite Dangerous"
        self.logs.mkdir(parents=True)
        for name, value in (("DATA_DIR", self.root / "data"), ("CACHE_DIR", self.root / "data" / "cache"),
                            ("ROAMING", self.root / "roaming"), ("LOCAL", self.root / "local"),
                            ("saved_games", lambda: self.root / "Saved Games")):
            self.patch(config, name, value)
        env = {k: v for k, v in os.environ.items() if k not in ("ED_JOURNAL_DIR", "SRVSURVEY_DIR")}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def patch(self, target, name, value):
        patch = mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, name, lines, folder=None, mode="w"):
        with open((folder or self.logs) / f"Journal.{name}.log", mode, encoding="utf-8", newline="") as f:
            f.write("".join(line + "\n" for line in lines))

    def survey(self, version="1.1.0.0", root=None, **files):
        folder = (root or self.root / "roaming") / "SrvSurvey" / "SrvSurvey" / version
        folder.mkdir(parents=True)
        for name, data in files.items():
            (folder / (name.replace("_", "-") + ".json")).write_text(json.dumps(data), "utf-8")
        return folder

    def watcher(self):
        return journal.JournalWatcher(save_path=self.root / "journals.json")

    def found(self, me, region=0, fid="F1"):
        return progress.found(fid, me, ITEMS, region)


class JournalTests(Case):
    def test_two_clients_running_together(self):
        self.write("2026-01-01T100000.01", [*login("2026-01-01T10:00:00Z", "F1", "Ann"), jump("2026-01-01T10:01:00Z", "Sol")])
        self.write("2026-01-01T110000.01", [*login("2026-01-01T11:00:00Z", "F2", "Bob"), jump("2026-01-01T11:01:00Z", "Achenar")])
        w = self.watcher()
        w.update()
        self.write("2026-01-01T100000.01", [jump("2026-01-01T12:00:00Z", "Lave"), codex_entry("2026-01-01T12:01:00Z", 1)], mode="a")
        c = w.update()
        self.assertEqual((c["F1"]["system"], c["F2"]["system"]), ("Lave", "Achenar"))
        self.assertEqual((self.found(c["F1"]), self.found(c["F2"], fid="F2")), ({1}, set()))
        self.assertGreater(c["F2"]["session"], c["F1"]["session"])  # so Bob stays the active one

    def test_scans_and_regions(self):
        organic = dict(ScanType="Log", SystemAddress=5)
        self.write("2026-01-01T100000.01", [
            *login("2026-01-01T10:00:00Z", "F1", "Ann"), jump("2026-01-01T10:01:00Z", "Sol"),
            codex_entry("2026-01-01T10:02:00Z", 1, region=7),
            event("2026-01-01T10:03:00Z", "ScanOrganic", Variant="$Two;", **organic),
            event("2026-01-01T10:04:00Z", "ScanOrganic", Species="$old;", **organic),
            event("2026-01-01T10:05:00Z", "ScanOrganic", Variant="$Three;", ScanType="Log", SystemAddress=99)])
        me = self.watcher().update()["F1"]
        self.assertEqual(self.found(me), {1, 2, 3})
        self.assertEqual((self.found(me, 7), self.found(me, 18)), ({1}, {2}))

    def test_reset_save_and_legacy_galaxy(self):
        self.write("2026-01-01T100000.01", [
            *login("2026-01-01T10:00:00Z", "F1", "Ann"), codex_entry("2026-01-01T10:01:00Z", 1),
            event("2026-01-01T10:02:00Z", "ClearSavedGame", Name="Ann", FID="F1"), codex_entry("2026-01-01T10:03:00Z", 2)])
        self.write("2026-01-02T100000.01", [*login("2026-01-02T10:00:00Z", "F1", "Ann", "3.8"),
                                            jump("2026-01-02T10:01:00Z", "Legacy"), codex_entry("2026-01-02T10:02:00Z", 3)])
        self.survey(F1_codex={"codexFirsts": {"1": "2026-01-01T10:01:00_5_1"}})
        me = self.watcher().update()["F1"]
        self.assertEqual((self.found(me), me["system"]), ({2}, None))

    def test_continued_session_and_half_written_line(self):
        self.write("2026-01-01T100000.01", [*login("2026-01-01T10:00:00Z", "F1", "Ann")])
        self.write("2026-01-01T100000.02", [event("2026-01-01T11:00:00Z", "Fileheader", gameversion="4.5"),
                                            codex_entry("2026-01-01T11:01:00Z", 1), "{damaged"])
        whole = codex_entry("2026-01-01T11:02:00Z", 2) + "\n"
        path = self.logs / "Journal.2026-01-01T100000.02.log"
        with open(path, "a", newline="") as f:
            f.write(whole[:20])
        w = self.watcher()
        self.assertEqual(self.found(w.update()["F1"]), {1})
        with open(path, "a", newline="") as f:
            f.write(whole[20:])
        self.assertEqual(self.found(w.update()["F1"]), {1, 2})

    def test_restart_keeps_scans_from_deleted_journals(self):
        self.write("210131000000.01", [*login("2021-01-31T00:00:00Z", "F1", "Ann"), codex_entry("2021-01-31T00:01:00Z", 1)])
        self.watcher().update()
        next(self.logs.iterdir()).unlink()
        self.write("2026-01-01T100000.01", [*login("2026-01-01T10:00:00Z", "F1", "Ann"), codex_entry("2026-01-01T10:01:00Z", 2)])
        self.assertEqual(self.found(self.watcher().update()["F1"]), {1, 2})


class FolderTests(Case):
    def test_no_journals_anywhere(self):
        self.assertEqual(config.journal_dirs(), [])
        self.assertIsNone(config.srvsurvey_dir())

    def test_srvsurvey_points_to_the_journals(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.write("2026-01-01T100000.01", [], elsewhere)
        self.survey(settings={"watchedJournalFolder": str(elsewhere)})
        self.assertEqual(config.journal_dirs(), [(elsewhere, "automatic")])

    def test_newest_srvsurvey_version(self):
        self.survey("1.9.0.0")
        newest = self.survey("1.10.0.0")
        self.assertEqual(config.srvsurvey_dir(), newest)

    def test_store_version_of_srvsurvey(self):
        folder = self.survey(root=self.root / "local" / "Packages" / "1.SrvSurvey_x" / "LocalCache" / "Roaming")
        self.assertEqual(config.srvsurvey_dir(), folder)

    def test_environment_wins(self):
        with mock.patch.dict(os.environ, ED_JOURNAL_DIR=str(self.root)):
            self.assertEqual(config.journal_dirs(), [(self.root, "environment")])


class ApiTests(Case):
    def setUp(self):
        super().setUp()
        self.patch(app, "journal", self.watcher())
        self.patch(codex, "load_reference", lambda: ITEMS)
        self.client = app.app.test_client()
        self.client.environ_base["HTTP_X_CODEX_TOKEN"] = app.TOKEN

    def post(self, path, **body):
        return self.client.post(path, json=body)

    def test_first_run_then_adding_a_folder(self):
        state = self.client.get("/api/state").get_json()
        self.assertIsNone(state["commander"])
        self.assertIn("Settings", state["problem"])
        self.assertEqual(self.client.get("/api/missing").status_code, 400)
        other = self.root / "other"
        other.mkdir()
        self.assertEqual(self.post("/api/settings", add_journals=str(other)).status_code, 400)
        self.write("2026-01-01T100000.01", [*login("2026-01-01T10:00:00Z", "F1", "Ann")], other)
        self.assertEqual(self.post("/api/settings", add_journals=str(other)).status_code, 200)
        self.assertEqual(self.client.get("/api/state").get_json()["commander"], "Ann")
        self.post("/api/settings", remove_journals=str(other))
        self.assertIsNone(self.client.get("/api/state").get_json()["commander"])

    def test_other_websites_are_refused(self):
        stranger = app.app.test_client()
        self.assertEqual(stranger.get("/api/state").status_code, 403)
        self.assertEqual(stranger.post("/api/settings", json={}).status_code, 403)
        self.assertEqual(self.client.get("/", headers={"Host": "evil.example:5077"}).status_code, 403)
        self.assertEqual(self.client.get("/", headers={"Host": "127.0.0.1:5077"}).status_code, 200)

    def test_about_and_coffee_button(self):
        page = lambda: self.client.get("/").get_data(as_text=True)
        for text in (config.VERSION, config.DEVELOPER, f"© {config.COPYRIGHT}", f"Copyright (c) {config.COPYRIGHT}", "not affiliated with", "MIT License"):
            self.assertIn(text, page())
        self.patch(config, "KOFI", "")
        self.assertNotIn("ko-fi.com", page())
        config.KOFI = "someone"  # put back by the patch above
        self.assertEqual(page().count("https://ko-fi.com/someone"), 2)
        config.change_settings(language="en")
        for name in app.COFFEES:
            with mock.patch.object(app.random, "choice", return_value=name):
                self.assertIn(f"Buy me {'an' if name[0] == 'A' else 'a'} {name}</span>", page())
        for name, kind in (("logo.svg", "image/svg+xml"), ("langforge.png", "image/png")):
            with self.client.get(f"/{name}") as picture:
                self.assertEqual((picture.status_code, picture.mimetype), (200, kind))

    def test_update_link_can_be_turned_off(self):
        self.write("2026-01-01T100000.01", login("2026-01-01T10:00:00Z", "F1", "Ann"))
        self.patch(updates, "latest", {"version": "9.0.0", "url": "x"})
        shown = lambda: self.client.get("/api/state").get_json()["update"]
        self.assertEqual(shown()["version"], "9.0.0")
        self.assertEqual(self.post("/api/settings", check_updates="off").get_json()["check_updates"], "off")
        self.assertIsNone(shown())

    def test_choices_are_remembered(self):
        self.post("/api/choices", radius="500", dest="</script>")
        self.post("/api/choices", radius=None)
        self.assertEqual(app.page_choices(), {"dest": "</script>"})
        self.assertNotIn('"</script>', self.client.get("/").get_data(as_text=True))
        self.assertEqual(self.post("/api/choices", radius=5).status_code, 400)

    def test_choosing_a_commander(self):
        for n, (fid, name) in enumerate((("F1", "Ann"), ("F2", "Bob"))):
            self.write(f"2026-01-0{n + 1}T100000.01", login(f"2026-01-0{n + 1}T10:00:00Z", fid, name))
        name = lambda: [self.client.get("/api/state").get_json()[k] for k in ("commander", "following")]
        self.assertEqual(name(), ["Bob", True])
        self.post("/api/settings", commander="F1")
        self.assertEqual(name(), ["Ann", False])
        self.post("/api/settings", commander="")
        self.assertEqual(name(), ["Bob", True])

    def test_marking_by_hand(self):
        self.write("2026-01-01T100000.01", [*login("2026-01-01T10:00:00Z", "F1", "Ann"), jump("2026-01-01T10:01:00Z", "Sol")])
        count = lambda: self.client.get("/api/state").get_json()["found"]
        self.post("/api/mark", id=1, region=0, on=True)
        self.post("/api/mark", id=2, region=18, on=True)
        self.assertEqual(count(), [2, 1])
        self.post("/api/mark", id=2, region=0, on=False)
        self.assertEqual(count(), [1, 0])
        self.assertEqual(self.post("/api/mark", id=77, region=0, on=True).status_code, 400)


if __name__ == "__main__":
    unittest.main()
