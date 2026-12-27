"""Light, dark and Elite Dangerous colours, and matching the Elite theme to a player's own HUD.

The colours themselves are at the top of static/style.css.
"""
import re
import sys
from pathlib import Path

import config

THEMES = ("system", "light", "dark", "elite")
CSS = (Path(__file__).parent / "static" / "style.css").read_text("utf-8")
HUD_FILE = Path("Frontier Developments", "Elite Dangerous", "Options", "Graphics", "GraphicsConfigurationOverride.xml")
STANDARD = [1, 0, 0, 0, 1, 0, 0, 0, 1]
_NUMBER = r"-?(?:\d+\.?\d*|\.\d+)"
# Each text colour, and what it's shown on. The rest are backgrounds and lines.
ON = {"text": ("bg", "panel", "next-bg", "bar", "open-row", "error-bg"), "dim": ("bg", "panel", "next-bg", "label", "open-row"),
      "accent": ("bg", "panel", "next-bg", "label", "open-row"), "good": ("bg", "panel", "good-bg"), "info": ("info-bg",),
      "on-accent": ("accent",), "on-good": ("good",), "on-coffee": ("coffee",)}
BACKGROUNDS = ("bg", "panel", "next-bg", "bar", "good-bg", "info-bg", "label", "open-row")
READABLE = 4.5  # the usual minimum contrast for text


# --- Reading the colours ---
def _block(selector):
    body = re.search(rf"^{re.escape(selector)} \{{(.*?)^\}}", CSS, re.S | re.M)[1]
    return dict(re.findall(r"--([\w-]+):\s*(light-dark\([^)]*\)|#\w+)", body))


def colours(theme):
    """{name: "#rrggbb"} for light, dark or elite."""
    if theme == "elite":
        return _block("[data-theme=elite]")
    side = 0 if theme == "light" else 1
    return {k: re.findall(r"#\w+", v)[side] for k, v in _block(":root").items()}


def _rgb(colour):
    return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]


def _hex(rgb):
    return "#" + "".join(f"{min(max(round(c), 0), 255):02x}" for c in rgb)


def luminance(colour):
    parts = [c / 255 for c in _rgb(colour)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


# --- The player's own HUD ---
def parse(text):
    """Nine numbers from the game's XML, a HUD editor link, or the numbers alone. None if it isn't one of those.

    They're in the game's order: what red becomes (as red, green, blue), then green, then blue.
    """
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    if re.search("<Matrix", text, re.I):
        rows = [re.search(rf"<Matrix{c}>(.*?)</Matrix{c}>", text, re.S | re.I) for c in ("Red", "Green", "Blue")]
        if not all(rows) or any(len(re.findall(_NUMBER, r[1])) != 3 for r in rows):
            return None
        text = " ".join(r[1] for r in rows)
    else:
        text = text.rpartition("#theme_")[2]
    if not re.fullmatch(rf"[\s,;_]*{_NUMBER}(?:[\s,;_]+{_NUMBER}){{8}}[\s,;_]*", text):
        return None
    numbers = [float(n) for n in re.findall(_NUMBER, text)]
    return numbers if all(abs(n) <= 5 for n in numbers) else None


def from_game():
    """The colours set in the game's own folder, or None if they're the standard ones."""
    try:
        found = parse((config.LOCAL / HUD_FILE).read_text("utf-8-sig", "replace"))
    except OSError:
        return None
    return found if found != STANDARD else None


def recolour(base, matrix):
    """The Elite theme as this HUD would show it, kept dark enough and bright enough to read."""
    def shift(colour):
        rgb = _rgb(colour)
        return _hex(sum(rgb[i] * matrix[3 * i + out] for i in range(3)) for out in range(3))

    fixed = ("error", "error-line", "error-bg", "shade")  # problems should always look like problems
    new = {k: v if k in fixed else shift(v) for k, v in base.items()}
    for k in BACKGROUNDS:
        while luminance(new[k]) > 0.05:
            new[k] = _hex(c * 0.9 for c in _rgb(new[k]))
    for k, behind in ON.items():
        if k.startswith("on-"):
            new[k] = max("#000000", "#ffffff", key=lambda c: contrast(c, new[behind[0]]))
            continue
        while min(contrast(new[k], new[b]) for b in behind) < READABLE:
            new[k] = _hex(c + (255 - c) * 0.1 + 1 for c in _rgb(new[k]))
    return new


# --- What's chosen ---
def chosen():
    theme = config.settings()["theme"]
    return theme if theme in THEMES else "system"


def custom():
    """Colours to use in place of the Elite theme's own, or {}."""
    hud = config.settings()["hud"]
    matrix = None if chosen() != "elite" or hud == "standard" else from_game() if hud == "game" else parse(hud)
    return recolour(colours("elite"), matrix) if matrix else {}


def windows_is_dark():
    if sys.platform != "win32":
        return True
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return not winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
    except OSError:
        return False


def is_dark():
    theme = chosen()
    return windows_is_dark() if theme == "system" else theme != "light"


def background():
    """For the window, before the page has loaded."""
    if chosen() == "elite":
        return {**colours("elite"), **custom()}["bg"]
    return colours("dark" if is_dark() else "light")["bg"]
