"""Deck files: carry a set from one PC to another, ready to play.

A .mydjdeck file is a zip holding
  manifest.json            name, mood, focus, the songs in play order with their genre tags
  audio/NN <file name>     the songs themselves
  analysis/<fp>.json       what MyDJ learned about each song (beats, sections, keys, lyrics)
  stems/<fp>_<part>.<ext>  the separated vocals and drums and their level maps

Everything MyDJ keeps about a song is keyed by the fingerprint of its audio file, and a copied
file keeps its fingerprint, so after an import the other PC plays the set without learning a
single song again.

An imported file is never trusted: only the names above are read, nothing is written outside
the chosen folders, sizes are capped, and files already on this PC are left as they are.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import threading
import time
import zipfile
import zlib
from pathlib import Path

from .analysis import cache_dir, fingerprint
from .stems import stems_dir

FORMAT = 1
SUFFIX = ".mydjdeck"
AUDIO_EXT = {".mp3", ".flac", ".wav", ".m4a", ".ogg", ".opus", ".aac", ".wma"}
MAX_SONGS = 1000
MAX_FILE = 2 << 30              # one member, unpacked
MAX_TOTAL = 64 << 30            # the whole deck, unpacked
SPARE = 512 << 20               # kept free on a drive a deck is written to
_FP = re.compile(r"^[0-9a-f]{32}$")
_ANALYSIS = re.compile(r"^analysis/([0-9a-f]{32})\.json$")
_STEM = re.compile(r"^stems/([0-9a-f]{32})_([a-z_]{1,24})\.(json|npy|flac)$")
_AUDIO = re.compile(r"^audio/([^/\\]{1,200})$")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def safe_name(name: str, fallback: str = "deck") -> str:
    """A single file or folder name that is legal on Windows and cannot climb out of its folder."""
    s = _BAD_NAME.sub(" ", str(name)).strip().strip(".").strip()
    s = re.sub(r"\s+", " ", s)[:120].rstrip(". ")
    if not s or s.lower().split(".")[0] in _RESERVED:
        s = fallback
    return s


DAMAGED = "The deck file is damaged. Copy it to this PC again, or export it again"
# What reading a broken zip raises: a bad header or checksum, a file cut short, bad compressed data,
# a password or a packing MyDJ never writes.
_BROKEN = (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError)
_cancel = threading.Event()


class Cancelled(ValueError):
    pass


def cancel() -> None:
    """Stop the export or import that is running. It leaves no half file."""
    _cancel.set()


@contextlib.contextmanager
def _in_words(where, again: str, broken=()):
    """Whatever Windows or a broken file says, in words that help. `again`: what to do next."""
    _cancel.clear()
    try:
        yield
    except broken:
        raise ValueError(DAMAGED) from None
    except OSError as e:
        if e.errno == 28 or getattr(e, "winerror", None) in (39, 112):
            raise ValueError(f"The disk filled up. Free some space on {Path(where).drive or 'it'} and {again}") from None
        if isinstance(e, PermissionError):
            raise ValueError(f"Windows does not let MyDJ write or read {Path(e.filename2 or e.filename or where).name}. "
                             "Close the program that has it open, or choose another folder") from None
        raise ValueError(f"{Path(e.filename or where).name} could not be read or written ({e.strerror or e}). "
                         "Is the drive still connected?") from None


class _Progress:
    """Tells on_progress(i, n, title, done, total, part) how far a deck file is: songs and bytes,
    a few times a second at most. part is "learned" (stems and analysis) or "songs"."""

    def __init__(self, tell, n: int, total: int):
        self.tell, self.n, self.total = tell, n, total
        self.i, self.title, self.part, self.done, self.at = 0, None, "learned", 0, 0.0

    def now(self) -> None:
        self.at = time.monotonic()
        if self.tell:
            self.tell(self.i, self.n, self.title, self.done, self.total, self.part)

    def song(self, i: int, title: str) -> None:
        self.i, self.title, self.part = i, title, "songs"
        self.now()

    def add(self, size: int) -> None:
        if _cancel.is_set():
            raise Cancelled("Stopped. Nothing half done was kept")
        self.done += size
        if time.monotonic() - self.at >= 0.2:
            self.now()

    def finish(self) -> None:
        self.i, self.title, self.done, self.part = self.n, None, self.total, "songs"
        self.now()


def _need_room(folder: Path, size: int) -> None:
    """Stop before a copy that cannot fit, instead of filling the drive and failing at the end."""
    free = shutil.disk_usage(folder).free
    if size and free < size + SPARE:
        where = Path(folder).resolve().drive
        raise ValueError(f"There is not enough space on {'drive ' + where if where else 'the disk'}: this needs "
                         f"{(size + SPARE) / 2**30:.1f} GB and {free / 2**30:.1f} GB is free. "
                         f"Free at least {max(0.1, (size + SPARE - free) / 2**30):.1f} GB and try again")


# --------------------------------------------------------------------------- export

def export_deck(out: str | Path, name: str, songs: list[dict], mood: str = "normal",
                focus: str = "off", on_progress=None) -> dict:
    """Write the songs (dicts with path, and optional title and genre) to a deck file.
    Songs whose file is missing are left out and listed. Returns a summary."""
    with _in_words(out, "export the deck again"):
        return _export(Path(out), name, songs, mood, focus, on_progress)


def _export(out: Path, name: str, songs: list[dict], mood: str, focus: str, on_progress) -> dict:
    if out.suffix.lower() != SUFFIX:
        out = out.with_name(out.name + SUFFIX)
    if not songs:
        raise ValueError("There are no songs to export")
    if len(songs) > MAX_SONGS:
        raise ValueError(f"A deck holds at most {MAX_SONGS} songs")
    ana, stm = cache_dir(), stems_dir()
    tmp = out.with_name(out.name + ".part")
    entries, missing, plan, learned = [], [], [], 0
    for s in songs:                          # what goes in, and how much it is
        src = Path(str(s.get("path", "")))
        if not src.is_file() or src.suffix.lower() not in AUDIO_EXT:
            missing.append(str(src))
            continue
        fp = fingerprint(src.resolve())
        extra = [f for f in [ana / f"{fp}.json", *sorted(stm.glob(f"{fp}_*"))]
                 if f.is_file() and (f.parent == ana or _STEM.match(f"stems/{f.name}"))]
        plan.append((s, src, fp, extra))
    if not plan:
        raise ValueError("None of the songs could be found on this PC")
    total = sum(f.stat().st_size for _, src, _, extra in plan for f in (src, *extra))
    _need_room(out.parent, total)
    tell = _Progress(on_progress, len(plan), total)
    try:
        with zipfile.ZipFile(tmp, "w", allowZip64=True) as z:
            for i, (s, src, fp, extra) in enumerate(plan):
                tell.song(i, src.stem)
                arc = f"{i + 1:03d} {safe_name(src.stem, 'song')}{src.suffix.lower()}"   # numbered: unique
                z.write(src, f"audio/{arc}", compress_type=zipfile.ZIP_STORED)   # audio is compressed already
                tell.add(src.stat().st_size)
                for f in extra:
                    kind = zipfile.ZIP_STORED if f.suffix == ".flac" else zipfile.ZIP_DEFLATED
                    z.write(f, f"{'analysis' if f.parent == ana else 'stems'}/{f.name}", compress_type=kind)
                    tell.add(f.stat().st_size)
                    learned += f.parent == ana
                entries.append({"file": arc, "fp": fp, "title": str(s.get("title") or src.stem),
                                "genre": str(s.get("genre") or "")})
            manifest = {"format": FORMAT, "app": "MyDJ", "name": str(name or "Deck"), "mood": str(mood),
                        "focus": str(focus), "saved": time.strftime("%Y-%m-%d %H:%M"), "songs": entries}
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        tmp.replace(out)
    except BaseException:
        with contextlib.suppress(OSError):       # the drive may be gone: say that, not this
            tmp.unlink(missing_ok=True)
        raise
    tell.finish()
    return {"file": str(out), "songs": len(entries), "learned": learned, "missing": missing,
            "bytes": out.stat().st_size}


# --------------------------------------------------------------------------- import

def _manifest(z: zipfile.ZipFile) -> dict:
    try:
        info = z.getinfo("manifest.json")
    except KeyError:
        raise ValueError("This is not a MyDJ deck file (it has no manifest)") from None
    if info.file_size > 4 << 20:
        raise ValueError("The deck's manifest is too large")
    try:
        m = json.loads(z.read(info).decode("utf-8"))
        newer = int(m.get("format", 0) or 0) > FORMAT
    except (ValueError, TypeError, AttributeError):
        raise ValueError("The deck's manifest is damaged") from None
    if not isinstance(m.get("songs"), list):
        raise ValueError("The deck's manifest is damaged")
    if newer:
        raise ValueError("This deck was made by a newer MyDJ: update MyDJ to open it")
    if len(m["songs"]) > MAX_SONGS:
        raise ValueError("The deck holds too many songs")
    return m


def _copy(z: zipfile.ZipFile, info: zipfile.ZipInfo, dst: Path, tell: _Progress) -> None:
    """Unpack one member to dst through a temp file, never past its declared size."""
    tmp = dst.with_name(dst.name + ".part")
    left = info.file_size
    try:
        with z.open(info) as r, tmp.open("wb") as w:
            while chunk := r.read(1 << 20):
                left -= len(chunk)
                if left < 0:
                    raise ValueError("The deck file is damaged (a file is larger than it says)")
                w.write(chunk)
                tell.add(len(chunk))
        if left:
            raise ValueError(DAMAGED)
        tmp.replace(dst)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def import_deck(src: str | Path, music_root: str | Path, on_progress=None) -> dict:
    """Unpack a deck file: songs into <music_root>/Decks/<deck name>, what MyDJ learned into its own
    caches. Returns the deck's name, mood and focus and its songs (new paths) in play order."""
    with _in_words(music_root, "import the deck again: it goes on where it stopped", _BROKEN):
        return _import(Path(src), music_root, on_progress)


def _import(src: Path, music_root: str | Path, on_progress) -> dict:
    if not zipfile.is_zipfile(src):
        raise ValueError("This is not a MyDJ deck file")
    with zipfile.ZipFile(src) as z:
        m = _manifest(z)
        infos = z.infolist()
        total = sum(i.file_size for i in infos)
        if total > MAX_TOTAL or any(i.file_size > MAX_FILE for i in infos):
            raise ValueError("The deck file is too large to open")
        by_name = {i.filename: i for i in infos if not i.is_dir()}

        name = safe_name(str(m.get("name") or src.stem))
        folder = Path(music_root) / "Decks" / name
        folder.mkdir(parents=True, exist_ok=True)
        ana, stm = cache_dir(), stems_dir()

        listed = [s for s in m["songs"] if isinstance(s, dict)]
        work = {n: i.file_size for n, i in by_name.items() if n.startswith(("analysis/", "stems/", "audio/"))}
        tell = _Progress(on_progress, len(listed), sum(work.values()))
        tell.now()
        # What is still to copy, by drive: the songs and what was learned can go to different ones.
        cache = sum(v for n, v in work.items()
                    if (n.startswith("stems/") and not (stm / Path(n).name).exists())
                    or (n.startswith("analysis/") and not (ana / Path(n).name).exists()))
        songs_size = sum(v for n, v in work.items() if n.startswith("audio/") and not (folder / safe_name(Path(n).name)).exists())
        if stm.resolve().drive == folder.resolve().drive:
            _need_room(folder, cache + songs_size)
        else:
            _need_room(stm, cache)
            _need_room(folder, songs_size)

        # What MyDJ learned: only fingerprint-named files, and never over what this PC has.
        for n, info in by_name.items():
            a, st = _ANALYSIS.match(n), _STEM.match(n)
            if a:
                dst = ana / f"{a.group(1)}.json"
            elif st:
                dst = stm / n.split("/", 1)[1]
            else:
                continue
            if dst.exists():
                tell.add(info.file_size)
                continue
            if dst.suffix == ".json":
                try:
                    json.loads(z.read(info).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    tell.add(info.file_size)
                    continue                            # a damaged entry is relearned, not loaded
            _copy(z, info, dst, tell)

        songs, changed = [], 0
        for k, s in enumerate(listed):
            am = _AUDIO.match(f"audio/{s.get('file', '')}")
            info = by_name.get(f"audio/{s.get('file', '')}") if am else None
            if info is None:
                continue
            fname = safe_name(am.group(1), f"song {k + 1}")
            if Path(fname).suffix.lower() not in AUDIO_EXT:
                continue
            tell.song(k, Path(fname).stem)
            dst, n = folder / fname, 1
            while dst.exists() and dst.stat().st_size != info.file_size:   # a different song: new name
                n += 1
                dst = folder / f"{Path(fname).stem} ({n}){Path(fname).suffix}"
            if dst.exists():
                tell.add(info.file_size)
            else:
                _copy(z, info, dst, tell)
            fp = str(s.get("fp", ""))
            if _FP.match(fp) and fingerprint(dst.resolve()) != fp:
                changed += 1                            # still plays; MyDJ just learns it again
            songs.append({"path": str(dst.resolve()), "title": str(s.get("title") or dst.stem)[:300],
                          "genre": str(s.get("genre") or "")[:60]})
    if not songs:
        raise ValueError("The deck file holds no songs")
    tell.finish()
    mood = str(m.get("mood", "normal"))
    return {"name": name, "folder": str(folder.resolve()),
            "mood": mood if mood in ("chill", "normal", "hype") else "normal",
            "focus": str(m.get("focus", "off"))[:80], "songs": songs, "relearn": changed}
