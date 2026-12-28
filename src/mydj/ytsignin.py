"""The user's own YouTube sign-in, for when YouTube asks to confirm they are not a bot.

Off until the user picks a browser or a cookies.txt file. Only that choice is stored (the browser's
name or the file's path): no cookie is ever read into MyDJ's settings, copied or logged. The
downloader reads them itself, on this computer, and only after YouTube has refused without them.
Phones cannot reach this (see PHONE_AI in remote.rs).
"""

from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path

from .ytsource import load_settings, save_settings

BROWSERS = ("chrome", "brave", "edge", "firefox")   # the only names ever handed to the downloader
KEY = "youtube_signin"
MOST_BYTES = 10_000_000

BLOCKED = "YouTube is blocking this download and asks to confirm you are not a bot."
BLOCKED_SIGNED = "YouTube is still blocking this download, even with your YouTube sign-in."
UNREADABLE = ("MyDJ could not read your YouTube sign-in. " +
              ("On Windows, Chrome, Edge and Brave often cannot be read: they lock it while open and encrypt it. "
               "Use Firefox or a cookies.txt file." if sys.platform == "win32" else
               "Close that browser completely and try again, or use Firefox or a cookies.txt file."))


def trouble(message) -> str | None:
    """'blocked' for YouTube's bot check, 'unreadable' when the sign-in could not be read."""
    low = str(message).lower()
    if "not a bot" in low:                       # before "cookie": the bot message names cookies too
        return "blocked"
    if any(w in low for w in ("cookie", "keychain", "dpapi", "decrypt")):
        return "unreadable"
    return None


def _roots(browser: str) -> list[Path]:
    """Where a browser keeps its profiles on this computer."""
    home = Path.home()
    if sys.platform == "win32":
        local = Path(os.getenv("LOCALAPPDATA") or home / "AppData" / "Local")
        roaming = Path(os.getenv("APPDATA") or home / "AppData" / "Roaming")
        return {"chrome": [local / "Google/Chrome/User Data"],
                "brave": [local / "BraveSoftware/Brave-Browser/User Data"],
                "edge": [local / "Microsoft/Edge/User Data"],
                "firefox": [roaming / "Mozilla/Firefox/Profiles",
                            local / "Packages/Mozilla.Firefox_n80bbvh6b1yt2/LocalCache/Roaming/Mozilla/Firefox/Profiles"]}[browser]
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
        return {"chrome": [base / "Google/Chrome"], "brave": [base / "BraveSoftware/Brave-Browser"],
                "edge": [base / "Microsoft Edge"], "firefox": [base / "Firefox/Profiles"]}[browser]
    config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
    return {"chrome": [config / "google-chrome"], "brave": [config / "BraveSoftware/Brave-Browser"],
            "edge": [config / "microsoft-edge"], "firefox": [home / ".mozilla/firefox", config / "mozilla/firefox"]}[browser]


def installed() -> list[str]:
    """Browsers that have a profile with cookies here. Only checks that the files exist."""
    patterns = {"firefox": ("*/cookies.sqlite",)}
    out = []
    for b in BROWSERS:
        try:
            if any(next(r.glob(p), None) for r in _roots(b) for p in patterns.get(b, ("*/Cookies", "*/Network/Cookies"))):
                out.append(b)
        except OSError:
            pass
    return out


def check_file(path) -> str:
    """The path of a usable cookies.txt, or a ValueError that says what is wrong with it.
    The message never repeats anything from inside the file."""
    s = str(path or "")
    if not s or len(s) > 1000 or "\x00" in s or s.startswith(("\\\\", "//")) or not Path(s).is_absolute():
        raise ValueError("Pick a cookies.txt file on this computer.")
    p = Path(s)
    if p.suffix.lower() != ".txt" or not p.is_file():
        raise ValueError("Pick a cookies.txt file on this computer.")
    try:
        if p.stat().st_size > MOST_BYTES:
            raise ValueError("That file is too big to be a cookies.txt file.")
        lines = p.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        raise ValueError("That file could not be read as a cookies.txt file.") from None
    if not lines or not re.match(r"#( Netscape)? HTTP Cookie File", lines[0]):
        raise ValueError("That is not a cookies.txt file (Netscape format).")
    domains = (l.removeprefix("#HttpOnly_").split("\t") for l in lines)
    if not any(len(f) == 7 and (f[0].lstrip(".") == "youtube.com" or f[0].endswith(".youtube.com")) for f in domains):
        raise ValueError("That cookies.txt file has no YouTube sign-in in it. Export it while signed in on youtube.com.")
    return str(p)


def _chosen() -> tuple[str, str]:
    """(browser, file) as saved, at most one of them set. Anything unknown counts as off."""
    c = load_settings().get(KEY)
    c = c if isinstance(c, dict) else {}
    browser, file = c.get("browser"), c.get("file")
    return (browser if browser in BROWSERS else ""), (file if isinstance(file, str) and not browser else "")


def engine_settings() -> dict:
    """The two sign-in settings for a YT7th job. Always both, so that nothing saved in the user's
    own YT7th app is used while this is off."""
    browser, file = _chosen()
    if file:
        try:
            file = check_file(file)
        except ValueError:
            file = ""
    return {"cookies_browser": browser or "none", "cookies_file": file}


def ydl_opts() -> dict:
    """The same choice for yt-dlp run here (lists and searches); empty when off. A file is handed
    over in memory, so reading a list never rewrites it."""
    s = engine_settings()
    if s["cookies_file"]:
        return {"cookiefile": io.StringIO(Path(s["cookies_file"]).read_text(encoding="utf-8"))}
    if s["cookies_browser"] != "none":
        return {"cookiesfrombrowser": (s["cookies_browser"],)}
    return {}


def status() -> dict:
    browser, file = _chosen()
    return {"on": bool(browser or file), "browser": browser, "file": file,
            "missing": bool(file) and not Path(file).is_file(), "browsers": installed()}


def change(a: dict) -> dict:
    """The window's command: nothing to read it, {browser}, {file} or {off} to change it."""
    new = None
    if a.get("off"):
        new = {}
    elif a.get("browser") is not None:
        if a["browser"] not in installed():       # installed() only ever holds names from BROWSERS
            raise ValueError("That browser has no profile on this computer.")
        new = {"browser": a["browser"]}
    elif a.get("file") is not None:
        new = {"file": check_file(a["file"])}
    if new is not None:
        s = load_settings()
        s.pop(KEY, None)
        if new:
            s[KEY] = new
        save_settings(s)
    return status()
