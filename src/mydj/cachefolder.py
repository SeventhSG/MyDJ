"""The files MyDJ keeps to be fast and can make again: how much they take, and clearing them.

Only names MyDJ gives such files are touched, in the folders listed here, so songs, playlists,
settings, sounds, keys, add-ons, votes, learned models and the AI models are never candidates. A
cache folder may be a junction to another drive: what is inside goes, the junction stays. A link
inside a cache folder is left alone and never followed."""

import os
import re
import stat
from pathlib import Path

SONG = re.compile(r"[0-9a-f]{32}[._].+")                       # {fingerprint}_vocals.flac, {fingerprint}.json
AUDIO = re.compile(r"(deck|chunk|voice|sfx)_.+")
WORK = re.compile(r"[0-9a-f]{32}")
FETCH = re.compile(r"\d+-\d+")
# folder -> (what MyDJ calls its files there, are they folders)
FOLDERS = {"stems": (SONG, False), "analysis": (SONG, False), "live": (AUDIO, False),
           "clips": (WORK, True), "downloads": (FETCH, True)}


def _is_link(e: os.DirEntry) -> bool:
    st = e.stat(follow_symlinks=False)
    return e.is_symlink() or bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _scan(folder) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as it:
            return list(it)
    except FileNotFoundError:
        return []


class _Walk:
    def __init__(self, delete: bool):
        self.delete, self.bytes, self.files, self.failed, self.why = delete, 0, 0, 0, ""

    def _fail(self, e: OSError) -> None:
        self.failed += 1
        self.why = self.why or (e.strerror or str(e))

    def file(self, e: os.DirEntry) -> None:
        try:
            size = e.stat(follow_symlinks=False).st_size
            if self.delete:
                os.unlink(e.path)
            self.bytes += size
            self.files += 1
        except FileNotFoundError:
            pass
        except OSError as x:                                    # open in another program, or no rights
            self._fail(x)

    def tree(self, e: os.DirEntry) -> None:
        """Everything in a folder of MyDJ's own, then the folder; a link in it stays, and so does the folder."""
        try:
            inside = _scan(e.path)
        except OSError as x:
            self._fail(x)
            return
        for x in inside:
            try:
                if _is_link(x):
                    continue
                self.tree(x) if x.is_dir(follow_symlinks=False) else self.file(x)
            except OSError as err:
                self._fail(err)
        if self.delete:
            try:
                os.rmdir(e.path)
            except OSError:
                pass

    def folder(self, path: Path, names: re.Pattern, dirs: bool) -> None:
        try:
            entries = _scan(path)
        except OSError as x:
            self._fail(x)
            return
        for e in entries:
            try:
                if not names.fullmatch(e.name) or _is_link(e) or e.is_dir(follow_symlinks=False) != dirs:
                    continue
                self.tree(e) if dirs else self.file(e)
            except OSError as x:
                self._fail(x)


def _run(delete: bool, installed: bool) -> dict:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "MyDJ"
    w = _Walk(delete)
    for name, (names, dirs) in FOLDERS.items():
        w.folder(base / name, names, dirs)
    if installed:                                               # while MyDJ installs, uv works in there
        for e in _scan(base):
            if e.name == "uv-cache" and (base / e.name / "CACHEDIR.TAG").is_file():      # uv's own mark
                w.folder(base / "uv-cache", re.compile(r".+"), True)
                w.folder(base / "uv-cache", re.compile(r".+"), False)
    return {"bytes": w.bytes, "files": w.files, "failed": w.failed, "why": w.why}


def size(installed: bool = False) -> dict:
    return _run(False, installed)


def clear(installed: bool = False) -> dict:
    return _run(True, installed)
