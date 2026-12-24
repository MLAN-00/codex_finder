import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("CODEX_DATA_DIR", tempfile.mkdtemp(prefix="codex-tests-"))  # never touch real settings
sys.path.insert(0, str(Path(__file__).parent.parent))
import app
import config
import themes

XML = """<?xml version="1.0" encoding="UTF-8" ?>
<GraphicsConfig><GUIColour><Default>
  <!-- <MatrixRed> 9, 9, 9 </MatrixRed> -->
  <MatrixRed> 0.2, 0.5, 1 </MatrixRed>
  <MatrixGreen> 0, 1, -.3 </MatrixGreen>
  <MatrixBlue> 1, 0, 0 </MatrixBlue>
</Default></GUIColour></GraphicsConfig>"""
NUMBERS = [0.2, 0.5, 1, 0, 1, -0.3, 1, 0, 0]


class ColourTests(unittest.TestCase):
    def readable(self, name, c):
        for text, behind in {**themes.ON, "error": ("bg", "panel")}.items():
            for b in behind:
                self.assertGreaterEqual(themes.contrast(c[text], c[b]), themes.READABLE, f"{name}: {text} {c[text]} on {b} {c[b]}")

    def test_text_is_readable_in_every_theme(self):
        for name in ("light", "dark", "elite"):
            c = themes.colours(name)
            self.readable(name, c)
            for b in ("bg", "panel"):  # small print is slightly see-through
                quiet = themes._hex(0.8 * q + 0.2 * p for q, p in zip(themes._rgb(c["dim"]), themes._rgb(c[b])))
                self.assertGreaterEqual(themes.contrast(quiet, c[b]), themes.READABLE, f"{name}: small print on {b}")

    def test_text_is_readable_whatever_the_hud(self):
        base = themes.colours("elite")
        for matrix in (NUMBERS, [0] * 9, [5] * 9, [-1] * 9, [0, 0, 1, 0, 0, 1, 0, 0, 1], [0, 1, 0, 0, 0, 1, 1, 0, 0], [.3] * 9):
            self.readable(str(matrix), themes.recolour(base, matrix))

    def test_every_theme_sets_every_colour(self):
        self.assertEqual(set(themes.colours("dark")), set(themes.colours("elite")))
        used = set(re.findall(r"var\(--([\w-]+)\)", themes.CSS))
        self.assertEqual(used, set(themes.colours("dark")))

    def test_no_colour_is_fixed_elsewhere(self):
        rest = themes.CSS[themes.CSS.index("* { box-sizing"):]
        self.assertEqual([], re.findall(r"#[0-9a-fA-F]{3,8}(?=[;\s,)}])(?!\s*\{)|\brgba?\(", rest))


class HudTests(unittest.TestCase):
    def test_reading_a_theme(self):
        link = "https://arkku.com/elite/hud_editor/#theme_0.2_0.5_1_0_1_-0.3_1_0_0"
        for text in (XML, XML.replace("\n", ""), link, link.partition("#")[1] + link.partition("#")[2], "0.2,0.5,1 0,1,-0.3 1,0,0"):
            self.assertEqual(NUMBERS, themes.parse(text), text)

    def test_anything_else_is_refused(self):
        for text in ("", "orange", "1 2 3", "1 0 0 0 1 0 0 0 1 0", "1 0 0 0 1 0 0 0 99", "https://arkku.com/elite/hud_editor/",
                     XML.replace("MatrixBlue", "Other"), XML.replace("1, 0, 0", "1, 0"), "1 0 0 0 1 0 0 0 1; color:red"):
            self.assertIsNone(themes.parse(text), text)

    def test_rows_say_what_each_colour_becomes(self):
        base = {**themes.colours("elite"), "line": "#ff0000", "find-line": "#00ff00"}
        new = themes.recolour(base, [0, 0, 1, 1, 0, 0, 0, 1, 0])  # red to blue, green to red
        self.assertEqual(("#0000ff", "#ff0000"), (new["line"], new["find-line"]))


class SettingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("DATA_DIR", "LOCAL"):
            patch = mock.patch.object(config, name, self.root / name)
            patch.start()
            self.addCleanup(patch.stop)
        self.client = app.app.test_client()
        self.client.environ_base["HTTP_X_CODEX_TOKEN"] = app.TOKEN

    def choose(self, **change):
        return self.client.post("/api/settings", json=change)

    def page(self):
        return re.search("<html[^>]*>", self.client.get("/").get_data(as_text=True))[0]

    def test_choosing_a_theme(self):
        self.assertIn('data-theme="system"', self.page())
        with mock.patch.object(app, "theme_changed") as changed:
            self.assertEqual("light", self.choose(theme="light").get_json()["theme"])
            self.choose(theme="gone")
            changed.assert_called_once()
        self.assertIn('data-theme="light"', self.page())
        self.assertEqual("#f3f5f5", themes.background())
        self.assertFalse(themes.is_dark())
        with mock.patch.object(themes, "windows_is_dark", lambda: True):
            self.choose(theme="system")
            self.assertEqual("#101416", themes.background())

    def test_elite_follows_the_game(self):
        self.assertEqual({}, self.choose(theme="elite").get_json()["colours"])
        self.assertNotIn("style=", self.page())
        hud = self.root / "LOCAL" / themes.HUD_FILE
        hud.parent.mkdir(parents=True)
        hud.write_text('<?xml version="1.0" encoding="UTF-8" ?>\n<GraphicsConfig />', "utf-8")
        self.assertFalse(self.client.get("/api/settings").get_json()["hud_in_game"])
        hud.write_text(XML, "utf-8")
        found = self.client.get("/api/settings").get_json()
        self.assertTrue(found["hud_in_game"])
        self.assertIn("--accent:" + found["colours"]["accent"], self.page())
        self.assertEqual({}, self.choose(hud="standard").get_json()["colours"])
        self.assertEqual({}, self.choose(theme="dark", hud="game").get_json()["colours"])

    def test_pasting_a_theme(self):
        self.choose(theme="elite")
        d = self.choose(hud="#theme_0.2_0.5_1_0_1_-0.3_1_0_0").get_json()
        self.assertEqual("0.2 0.5 1 0 1 -0.3 1 0 0", d["hud"])
        self.assertTrue(d["colours"])
        self.assertEqual(400, self.choose(hud="nonsense").status_code)
        self.assertEqual("0.2 0.5 1 0 1 -0.3 1 0 0", config.settings()["hud"])


if __name__ == "__main__":
    unittest.main()
