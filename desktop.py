"""Codex Finder as a Windows app: the page in its own window, with no console or browser tab.

Run it with  pythonw desktop.py, or build an .exe with CodexFinder.spec.
"""
import ctypes
import hashlib
import logging
import os
import sys
import threading
import time
import webbrowser
import winreg
from ctypes import wintypes
from pathlib import Path

import config
from language import t

TITLE = "Codex Finder"
ICON = Path(__file__).parent / "assets" / "logo.ico"
WEBVIEW2_PAGE = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_KEY = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

log = logging.getLogger("codexfinder")
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.restype = wintypes.HANDLE
for _name in ("IsWindow", "IsIconic", "SetForegroundWindow"):
    getattr(user32, _name).argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
SW_NORMAL, SW_MAXIMIZED, SW_RESTORE = 1, 3, 9


class Placement(ctypes.Structure):
    """Windows' record of a window's position. Restoring it also handles screens that have gone."""
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("show", wintypes.UINT),
                ("min", wintypes.POINT), ("max", wintypes.POINT), ("normal", wintypes.RECT)]


for _name in ("GetWindowPlacement", "SetWindowPlacement"):
    getattr(user32, _name).argtypes = [wintypes.HWND, ctypes.POINTER(Placement)]


def message(text, buttons=0):
    return user32.MessageBoxW(None, text, TITLE, buttons | 0x40 | 0x10000)  # information icon, in front


# --- One copy at a time ---
def running_file():
    return config.DATA_DIR / "running.json"


def claim():
    """True if this is the only copy using this data folder. The claim lasts until the program ends."""
    name = "CodexFinder-" + hashlib.sha256(os.path.normcase(str(config.DATA_DIR)).encode()).hexdigest()[:16]
    claim.handle = kernel32.CreateMutexW(None, False, name)
    first = ctypes.get_last_error() != 183  # already exists
    claim.any = kernel32.CreateMutexW(None, False, "CodexFinder-Running")  # tells the installer to ask you to close it
    return first


def bring_other_forward():
    for _ in range(50):  # it may still be starting
        hwnd = config.read_json(running_file(), {}).get("window")
        if hwnd and user32.IsWindow(hwnd):
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True
        time.sleep(0.1)
    return False


# --- Window position ---
def save_placement(hwnd):
    p = Placement(length=ctypes.sizeof(Placement))
    if user32.GetWindowPlacement(hwnd, ctypes.byref(p)):
        r = p.normal
        # Closed while minimised: flag 2 means it was maximised before that
        big = p.show == SW_MAXIMIZED or (p.show == 2 and p.flags & 2)
        config.write_json(config.DATA_DIR / "window.json",
                          {"rect": [r.left, r.top, r.right, r.bottom], "maximized": bool(big)})


def restore_placement(hwnd):
    saved = config.read_json(config.DATA_DIR / "window.json", {})
    try:
        left, top, right, bottom = map(int, saved["rect"])
    except (KeyError, TypeError, ValueError):
        return
    if right - left < 300 or bottom - top < 200:
        return
    p = Placement(length=ctypes.sizeof(Placement), show=SW_MAXIMIZED if saved.get("maximized") else SW_NORMAL)
    p.normal = wintypes.RECT(left, top, right, bottom)
    user32.SetWindowPlacement(hwnd, ctypes.byref(p))


def has_webview2():
    for root, prefix in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"),
                         (winreg.HKEY_CURRENT_USER, "Software")):
        try:
            with winreg.OpenKey(root, rf"{prefix}\{WEBVIEW2_KEY}") as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def main():
    config.start_logging()
    if not claim():
        if not bring_other_forward():
            message(t("app_running"))
        return
    if not has_webview2():
        yes = 6
        if message(t("app_webview"), 4) == yes:
            webbrowser.open(WEBVIEW2_PAGE)
        return

    import webview
    from werkzeug.serving import make_server

    import app
    import themes
    import updates
    # Give the taskbar our own icon rather than Python's
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{config.DEVELOPER}.CodexFinder")
    server = make_server("127.0.0.1", 0, app.app, threaded=True)  # 0: any free port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app.location_map.keep_fresh()
    updates.keep_checking()

    window = webview.create_window(TITLE, f"http://127.0.0.1:{server.server_port}", width=1400, height=900,
                                   min_size=(760, 500), hidden=True, background_color=themes.background(),
                                   text_select=True, zoomable=True)

    def choose_folder(title):
        chosen = window.create_file_dialog(webview.FileDialog.FOLDER)
        return chosen[0] if chosen else ""

    handle = lambda: window.native.Handle.ToInt64()

    def colour_title_bar():
        dark = ctypes.c_int(themes.is_dark())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(handle()), 20, ctypes.byref(dark), 4)

    app.choose_folder = choose_folder
    app.theme_changed = colour_title_bar

    def opened():
        window.events.loaded.wait(15)  # avoids showing an empty window first
        try:
            restore_placement(handle())
            colour_title_bar()
        except Exception:
            log.exception("Couldn't restore the window's position")
        window.show()
        config.write_json(running_file(), {"window": handle()})

    def closing():
        try:
            save_placement(handle())
        except Exception:
            log.exception("Couldn't save the window's position")

    window.events.closing += closing
    webview.start(opened, gui="edgechromium", icon=str(ICON))
    server.shutdown()
    app.journal.save()
    running_file().unlink(missing_ok=True)


if __name__ == "__main__":
    code = 0
    try:
        main()
    except Exception:
        code = 1
        log.exception("Codex Finder couldn't start")
        message(t("app_failed", folder=config.LOG_DIR))
    logging.shutdown()
    os._exit(code)  # don't wait for downloads that are still under way
