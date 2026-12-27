"""Settings, and finding the folders the program needs.

Anything set in an environment variable wins, then settings.json, then what's found automatically.
"""
import ctypes
import json
import logging
import logging.handlers
import os
import re
import sys
import threading
import uuid
from pathlib import Path

VERSION = "0.10.0"
DEVELOPER = "LangForge"
COPYRIGHT = f"2026 {DEVELOPER}"  # keep in step with LICENSE
PROJECT_URL = "https://github.com/MLAN-00/codex_finder"
KOFI = "langforge"  # the page name in ko-fi.com/langforge. Leave it empty to hide the coffee buttons.

LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
ROAMING = Path(os.environ.get("APPDATA") or Path.home())

# Everything the program saves goes here, never beside the program itself
DATA_DIR = Path(os.environ.get("CODEX_DATA_DIR") or LOCAL / DEVELOPER / "CodexFinder")

# Downloaded location files are kept here, and re-downloaded once they are this old
CACHE_DIR = Path(os.environ.get("CODEX_CACHE_DIR") or DATA_DIR / "cache")
CACHE_DAYS = 7
LOG_DIR = DATA_DIR / "logs"
DOWNLOAD_THREADS = 6

# {category}/{entryid}.csv is added to this
DUMP_URL = os.environ.get("CODEX_DUMP_URL", "https://storage.googleapis.com/canonn-downloads/dumpr")
CANONN_API_URL = os.environ.get(
    "CANONN_API_URL", "https://us-central1-canonn-api-236217.cloudfunctions.net/query")
SPANSH_SYSTEMS_URL = "https://spansh.co.uk/api/systems/field_values/system_names"
SPANSH_STATIONS_URL = "https://spansh.co.uk/api/stations/search"

PORT = int(os.environ.get("PORT", 5077))
USER_AGENT = f"codex-finder/{VERSION} (+{PROJECT_URL})"

JOURNALS = "Journal.*.log"
_lock = threading.RLock()


def start_logging():
    """Problems go to a file, because the Windows app has no console to show them."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handlers = [logging.handlers.RotatingFileHandler(
        LOG_DIR / "codexfinder.log", maxBytes=500_000, backupCount=2, encoding="utf-8", delay=True)]
    if sys.stderr:  # there isn't one in a windowed app
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.WARNING, handlers=handlers, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # not every request
    log = logging.getLogger("codexfinder")
    log.setLevel(logging.INFO)
    log.info("Started")
    threading.excepthook = lambda a: log.error("Problem in the background", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


# --- Saved files ---
def read_json(path, default):
    try:
        data = json.loads(Path(path).read_text("utf-8-sig"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def write_json(path, data):
    """Written to one side first, so a crash can't leave half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def settings():
    """journal_dirs: extra folders to read. srvsurvey_dir: "" to find it. commander: "" to follow the active one.
    check_updates: "on" or "off". language: "" to use the game's.
    theme: one of themes.THEMES. hud: colours for the Elite theme: "game", "standard" or nine numbers."""
    defaults = {"journal_dirs": [], "srvsurvey_dir": "", "commander": "", "check_updates": "on", "language": "",
                "theme": "system", "hud": "game"}
    saved = read_json(DATA_DIR / "settings.json", {})
    return {k: saved[k] if isinstance(saved.get(k), type(v)) else v for k, v in defaults.items()}


def change_settings(**changes):
    with _lock:
        write_json(DATA_DIR / "settings.json", {**settings(), **changes})


# --- Folders ---
def saved_games():
    """Windows lets people move Saved Games, so ask where it is."""
    if sys.platform == "win32":
        folder_id = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("4C5C32FF-BB9D-43b0-B5B4-2D72E54EAAA4").bytes_le)
        found = ctypes.c_wchar_p()
        try:
            shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
            ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            failed = shell.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(found))
            path = found.value
            ole.CoTaskMemFree(found)
            if not failed and path:
                return Path(path)
        except OSError:
            pass
    return Path.home() / "Saved Games"


def has_journals(folder):
    try:
        return next(Path(folder).glob(JOURNALS), None) is not None
    except OSError:
        return False


def _version(path):
    return [int(n) for n in re.findall(r"\d+", path.name)]


def srvsurvey_dir():
    """SrvSurvey's newest data folder, or None. It has one for each version, e.g. 1.1.0.0."""
    chosen = os.environ.get("SRVSURVEY_DIR") or settings()["srvsurvey_dir"]
    if chosen:
        return Path(chosen) if Path(chosen).is_dir() else None
    roots = [ROAMING / "SrvSurvey" / "SrvSurvey",  # the usual place, then the Microsoft Store version's
             *(LOCAL / "Packages").glob("*SrvSurvey*/LocalCache/Roaming/SrvSurvey/SrvSurvey")]
    for root in roots:
        versions = [p for p in root.glob("*.*") if p.is_dir() and _version(p)]
        if versions:
            return max(versions, key=_version)
    return None


def _automatic_journal_dir():
    usual = saved_games() / "Frontier Developments" / "Elite Dangerous"
    if has_journals(usual):
        return usual
    survey = srvsurvey_dir()
    watched = read_json(survey / "settings.json", {}).get("watchedJournalFolder") if survey else None
    return Path(watched) if watched and has_journals(watched) else None


def journal_dirs():
    """[(folder, "environment", "automatic" or "added")]"""
    if os.environ.get("ED_JOURNAL_DIR"):
        return [(Path(os.environ["ED_JOURNAL_DIR"]), "environment")]
    found = _automatic_journal_dir()
    out = [(found, "automatic")] if found else []
    for d in map(Path, settings()["journal_dirs"]):
        if all(os.path.normcase(d) != os.path.normcase(o) for o, _ in out):
            out.append((d, "added"))
    return out
