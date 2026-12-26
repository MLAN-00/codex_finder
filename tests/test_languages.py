import json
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
import carriers
import codex
import config
import language

ROOT = Path(__file__).parent.parent
OTHERS = [code for code in language.FILES if code != "en"]
FORMS = {"ru": {"one", "few", "many", "other"}}  # the rest use one and other


def forms(text):
    return text if isinstance(text, dict) else {"": text}


def blanks(text):
    return set(re.findall(r"\{(\w+)\}", text))


class FileTests(unittest.TestCase):
    """Catches missing and damaged translations."""

    def test_every_language_is_here(self):
        self.assertEqual({"en", "fr", "de", "es", "ru", "pt-BR"}, set(language.FILES))

    def test_same_texts_with_the_same_blanks(self):
        english = language.FILES["en"]["text"]
        for code in OTHERS:
            texts = language.FILES[code]["text"]
            self.assertEqual(set(english), set(texts), code)
            for key, text in texts.items():
                with self.subTest(language=code, text=key):
                    self.assertEqual(isinstance(english[key], dict), isinstance(text, dict))
                    if isinstance(text, dict):
                        self.assertEqual(FORMS.get(code, {"one", "other"}), set(text))
                    for form in forms(text).values():
                        self.assertTrue(form.strip())
                        self.assertEqual(blanks(forms(english[key]).get("other") or english[key]), blanks(form))

    def test_no_text_is_given_twice(self):
        def once(pairs):
            self.assertEqual(len(pairs), len({k for k, _ in pairs}), [k for k, _ in pairs])
            return dict(pairs)
        for p in (ROOT / "locales").glob("*.json"):
            json.loads(p.read_text("utf-8"), object_pairs_hook=once)

    def test_every_text_the_code_asks_for_exists(self):
        english = set(language.FILES["en"]["text"])
        asked = set()
        for name in ("static/app.js", "templates/index.html", "app.py", "desktop.py"):
            source = (ROOT / name).read_text("utf-8")
            asked |= set(re.findall(r"""(?:\bt|UserError)\(["']([a-z_]+)["'][,)]""", source))
        asked |= {"category_" + c.lower() for c in (*codex.CATEGORIES, "every")}  # these are put together as needed
        asked |= {"service_" + s.lower().replace(" ", "_") for s in carriers.SERVICES}
        asked |= {"landing_" + who for who in ("all", "friends", "squadron", "squadron_friends", "none", "unknown")}
        self.assertGreater(len(asked), 100)
        self.assertEqual(set(), asked - english)

    def test_every_colour_and_type_has_a_name(self):
        english = {i["name"].partition(" - ")[2] for i in codex.load_reference().values()} - {""}
        self.assertGreater(len(english), 20)
        for code in OTHERS:
            names = language.FILES[code]["names"]
            self.assertEqual(set(), english - set(names), code)
            self.assertEqual(set(language.FILES["fr"]["names"]), set(names), code)
            for name, shown in names.items():
                self.assertEqual(name.startswith("*"), "*" in shown, f"{code}: {name}")


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        env = {"ED_JOURNAL_DIR": str(self.logs)}
        for patch in (mock.patch.object(config, "DATA_DIR", self.root / "data"), mock.patch.dict(os.environ, env),
                      mock.patch.object(language, "_current", None),
                      mock.patch.object(language, "from_windows", lambda: "es")):
            patch.start()
            self.addCleanup(patch.stop)
        self.client = app.app.test_client()
        self.client.environ_base["HTTP_X_CODEX_TOKEN"] = app.TOKEN

    def journal(self, said, day=1):
        (self.logs / f"Journal.2026-01-{day:02}T000000.01.log").write_text(
            json.dumps({"timestamp": "2026-01-01T00:00:00Z", "event": "Fileheader", "language": said}) + "\n", "utf-8")

    def test_settings_then_game_then_windows(self):
        self.assertEqual("es", language.choose())
        self.journal("Something/XX")
        self.assertEqual("es", language.choose())
        self.journal("French/FR", day=2)
        self.assertEqual("fr", language.choose())
        config.change_settings(language="ru")
        self.assertEqual("ru", language.choose())
        config.change_settings(language="gone")
        self.assertEqual("fr", language.choose())

    def test_how_journals_write_it(self):
        for said, code in (("English/UK", "en"), ("English\\UK", "en"), ("English/EN", "en"), ("German/DE", "de"), ("Spanish/ES", "es"),
                           ("Russian/RU", "ru"), ("Portuguese/BR", "pt-BR"), ("Deutsch/DE", "de"), ("Português/BR", "pt-BR")):
            self.journal(said)
            self.assertEqual(code, language.from_journal(), said)

    def test_windows_languages(self):
        self.assertEqual(["fr", "pt-BR", "en", None, None], [language.match(t) for t in ("fr_CA", "pt_PT", "en_US", "it_IT", None)])

    def test_page_and_errors_follow_the_setting(self):
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn('<html lang="es"', page)
        self.assertEqual("de", self.client.post("/api/settings", json={"language": "de"}).get_json()["language"])
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn('<html lang="de"', page)
        self.assertIn("Galaktisches Zentrum", page)
        self.assertIn('<a href="https://canonn.science"', page)
        self.assertIn('<span id="data-folder"></span>', page)
        self.assertIn("Gib einen Systemnamen ein", self.client.get("/api/system?q=").get_json()["error"])
        self.client.post("/api/settings", json={"language": "xx"})
        self.assertEqual("de", config.settings()["language"])

    def test_missing_translation_is_shown_in_english(self):
        gaps = {**language.FILES["fr"], "text": {}}
        with mock.patch.dict(language.FILES, fr=gaps):
            config.change_settings(language="fr")
            language.choose()
            self.assertEqual("Type a system name", language.t("error_no_name"))
            self.assertEqual("Go", language.details("fr")["text"]["go"])


if __name__ == "__main__":
    unittest.main()
