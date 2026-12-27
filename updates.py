"""Looks for a newer release on GitHub, once a day at most. It only ever shows links."""
import json
import logging
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import config

log = logging.getLogger("codexfinder")
CHECK_EVERY = 86400
latest = None  # {"version", "url", "kind", "download"} when there's something newer


def number(tag):
    """'v1.2.0-beta' -> (1, 2, 0), or None"""
    found = re.match(r"v?(\d+)\.(\d+)(?:\.(\d+))?", tag or "")
    return tuple(int(n or 0) for n in found.groups()) if found else None


def kind():
    """How this copy was set up, which is also how its download's name ends: "setup", "portable", or None from source."""
    if not getattr(sys, "frozen", False):
        return None
    installed = any(Path(sys.executable).parent.glob("unins*.exe"))  # left by the installer
    return "setup" if installed else "portable"


def download(release, wanted):
    """The address of a release's installer or portable zip, or None if it hasn't one."""
    ending = {"setup": "-setup.exe", "portable": "-portable.zip"}.get(wanted)
    for a in release.get("assets") or []:
        url = a.get("browser_download_url") or ""
        if ending and url.endswith(ending) and url.startswith(f"{config.PROJECT_URL}/releases/download/"):
            return url
    return None


def newest(releases, current=config.VERSION, wanted=None):
    """The newest release worth mentioning. Betas are only offered to people using a 0.x version."""
    mine, best = number(current), None
    for r in releases:
        v = number(r.get("tag_name"))
        if not v or v <= mine or r.get("draft") or (r.get("prerelease") and mine[0] > 0):
            continue
        if not best or v > best[0]:
            best = v, {"version": ".".join(map(str, v)), "url": f"{config.PROJECT_URL}/releases/tag/{r['tag_name']}",
                       "kind": wanted, "download": download(r, wanted)}
    return best and best[1]


def check():
    global latest
    api = config.PROJECT_URL.replace("https://github.com/", "https://api.github.com/repos/")
    req = urllib.request.Request(f"{api}/releases?per_page=20", headers={"User-Agent": config.USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            latest = newest(json.load(r), wanted=kind())
    except (OSError, ValueError, AttributeError, TypeError, KeyError) as e:
        log.info(f"Couldn't check for a new version: {e}")


def available():
    return latest if config.settings()["check_updates"] == "on" else None


def keep_checking():
    def watch():
        last = 0
        while True:
            if config.settings()["check_updates"] == "on" and time.time() - last >= CHECK_EVERY:
                last = time.time()
                check()
            time.sleep(60)
    threading.Thread(target=watch, daemon=True).start()
