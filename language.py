"""The page's text in each language the game supports, from locales/.

en.json is complete. Anything missing from another file is shown in English.
"""
import ctypes
import json
import locale
import re
from pathlib import Path

from markupsafe import Markup, escape

import config
from journal import newest_file

FILES = {p.stem: json.loads(p.read_text("utf-8")) for p in sorted((Path(__file__).parent / "locales").glob("*.json"))}
NAMES = {code: f["language"] for code, f in FILES.items()}
GAME = {"english": "en", "french": "fr", "german": "de", "spanish": "es", "russian": "ru", "portuguese": "pt-BR"}
_current = None


def match(tag):
    """Our closest language to a tag such as fr_CA or pt-PT, or None."""
    short = (tag or "").replace("_", "-").lower().split("-")[0]
    return next((code for code in FILES if short and code.lower().split("-")[0] == short), None)


def from_journal():
    """The language the game was last played in. Its journals say English/UK or English\\UK."""
    path = newest_file([d for d, _ in config.journal_dirs()])
    try:
        with open(path, encoding="utf-8") as f:
            said = json.loads(f.readline())["language"]
        name, _, country = re.sub(r"\\+", "/", said).lower().partition("/")
        return GAME.get(name) or match({"br": "pt"}.get(country, country))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def from_windows():
    try:
        return match(locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage()))
    except (AttributeError, OSError):
        return None


def choose():
    """Work out which language to use. Done each time the page is opened."""
    global _current
    chosen = config.settings()["language"]
    _current = chosen if chosen in FILES else from_journal() or from_windows() or "en"
    return _current


def current():
    return _current or choose()


def details(code):
    """Everything the page needs, with English filling any gaps."""
    mine = FILES[code]
    return {"code": "en-GB" if code == "en" else code, "text": {**FILES["en"]["text"], **mine["text"]}, "names": mine["names"]}


def region(number, name):
    return FILES[current()]["regions"].get(str(number), name)


def t(key, **values):
    return (FILES[current()]["text"].get(key) or FILES["en"]["text"][key]).format(**values)


def html(key, **values):
    """The same for the page, where a value may be a link."""
    return Markup(escape(FILES[current()]["text"].get(key) or FILES["en"]["text"][key])).format(**values)
