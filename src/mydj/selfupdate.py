"""Fetch a newer MyDJ installer from this project's GitHub releases, for the automatic update.

Only release assets of github.com/SeventhSG/MyDJ are fetched, over HTTPS, and the installer must
match the SHA-256 published next to it in the same release (MyDJ_<v>_x64-setup.exe.sha256).
That is the same trust as downloading the installer from the release page by hand; the app runs
it only after this check passed (see update_install in the Rust core).
"""

from __future__ import annotations

import hashlib
import os
import re
import urllib.request
from pathlib import Path

RELEASES = "https://github.com/SeventhSG/MyDJ/releases/download/"
VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
MAX_BYTES = 400 << 20
_HEX = re.compile(r"\b([0-9a-fA-F]{64})\b")


def update_dir() -> Path:
    d = Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "update"
    d.mkdir(parents=True, exist_ok=True)
    return d


def installer_name(version: str) -> str:
    return f"MyDJ_{version}_x64-setup.exe"


def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": "MyDJ-updater"})
    r = urllib.request.urlopen(req, timeout=timeout)   # follows GitHub's redirect to its file host
    if not r.geturl().startswith("https://"):
        r.close()
        raise ValueError("The update was redirected away from HTTPS")
    return r


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_installer(version: str, on_progress=None) -> dict:
    """Download (or reuse) the installer for `version` and check it. Returns its path."""
    version = str(version).lstrip("v")
    if not VERSION.match(version):
        raise ValueError("Not a release version")
    name = installer_name(version)
    url = f"{RELEASES}v{version}/{name}"
    d = update_dir()
    for old in d.glob("MyDJ_*"):                       # earlier updates and broken downloads
        if old.name != name:
            old.unlink(missing_ok=True)

    with _open(url + ".sha256", 30) as r:
        m = _HEX.search(r.read(4096).decode("ascii", "replace"))
    if not m:
        raise ValueError("The release has no checksum for its installer")
    want = m.group(1).lower()

    dst = d / name
    if dst.is_file() and _sha256(dst) == want:
        return {"path": str(dst), "version": version, "cached": True}

    tmp = d / (name + ".part")
    h, got = hashlib.sha256(), 0
    with _open(url, 60) as r, tmp.open("wb") as w:
        total = int(r.headers.get("Content-Length") or 0)
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            got += len(chunk)
            if got > MAX_BYTES:
                raise ValueError("The update is larger than any MyDJ installer")
            h.update(chunk)
            w.write(chunk)
            if on_progress:
                on_progress(got, total)
    if h.hexdigest() != want:
        tmp.unlink(missing_ok=True)
        raise ValueError("The downloaded update does not match its checksum: not installed")
    tmp.replace(dst)
    return {"path": str(dst), "version": version, "cached": False}
