"""Settings. The defaults should work as they are; edit only if something isn't found."""
import os
from pathlib import Path

# Where SrvSurvey keeps your progress (<FID>-codex.json) and the codex list (codexRef.json)
SRVSURVEY_DIR = Path(os.environ.get(
    "SRVSURVEY_DIR",
    Path(os.environ.get("APPDATA", Path.home())) / "SrvSurvey" / "SrvSurvey" / "1.1.0.0"))

# Where the game writes its journals
JOURNAL_DIR = Path(os.environ.get(
    "ED_JOURNAL_DIR",
    Path.home() / "Saved Games" / "Frontier Developments" / "Elite Dangerous"))

# Downloaded location files are kept here, and re-downloaded once they are this old
CACHE_DIR = Path(os.environ.get("CODEX_CACHE_DIR", Path(__file__).parent / "cache"))
CACHE_DAYS = 7
DOWNLOAD_THREADS = 6

# {category}/{entryid}.csv is added to this
DUMP_URL = os.environ.get("CODEX_DUMP_URL", "https://storage.googleapis.com/canonn-downloads/dumpr")
CANONN_API_URL = os.environ.get(
    "CANONN_API_URL", "https://us-central1-canonn-api-236217.cloudfunctions.net/query")
SPANSH_SYSTEMS_URL = "https://spansh.co.uk/api/systems/field_values/system_names"

PORT = int(os.environ.get("PORT", 5077))
USER_AGENT = "codex-finder/1.0 (personal Elite Dangerous tool)"
