"""Transition clips: one switch of the set as a short video to share.

The engine cuts the sound around the switch and measures it for every frame. The app draws the
pictures (viz/clip.ts), encodes them on the graphics card and hands them back in pieces; the
engine puts picture and sound together in one MP4.
"""

from __future__ import annotations

import base64
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

SR = 44100
FPS = 30
SECONDS = 30.0
PIECE_MAX = 4 << 20            # one piece of video from the app
VIDEO_MAX = 400 << 20
_ID = re.compile(r"^[0-9a-f]{32}$")


def root() -> Path:
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "clips"


def _work(ident) -> Path:
    if not isinstance(ident, str) or not _ID.fullmatch(ident) or not (root() / ident).is_dir():
        raise ValueError("This clip is gone. Open it again")
    return root() / ident


def videos() -> Path:
    """The Videos folder of this computer, also when it was moved to another drive."""
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                p = Path(os.path.expandvars(winreg.QueryValueEx(k, "My Video")[0]))
            if p.is_absolute():
                return p / "MyDJ"
        except OSError:
            pass
        return Path.home() / "Videos" / "MyDJ"
    return Path.home() / ("Movies" if sys.platform == "darwin" else "Videos") / "MyDJ"


def cut(tl: dict, i: int, seconds: float = SECONDS) -> tuple[float, float, float]:
    """Where the clip starts and ends, and the moment of the switch. Starts on a bar line, hears a
    little of the first song alone, and leaves at least a third for the second one."""
    x = tl["transitions"][i]
    drop = min(max(float(x.get("drop") or x["end"]), x["start"]), x["end"])
    t0 = drop - seconds / 2
    if x["start"] - t0 < 4:
        t0 = max(x["start"] - 4, drop - seconds * 0.61)
    t0 = min(max(0.0, t0), max(0.0, tl["duration"] - seconds))
    bars = ((tl["decks"][x["a"]].get("grid") or {}).get("bars")) or []
    before = [b for b in bars if t0 - 2.6 <= b <= t0 + 0.02]
    if before:
        t0 = float(before[-1])
    return t0, min(float(tl["duration"]), t0 + seconds), drop


def levels(y: np.ndarray) -> bytes:
    """24 band levels for every video frame, one byte each (0 is -90 dB, 255 is full scale)."""
    from .offline import Bands

    b = Bands()
    b.hop, b.fall = SR // FPS, float(np.exp(-1.0 / (0.12 * FPS)))
    return b.feed(y)


def build(tl: dict, i: int, sound) -> dict:
    """Cut the sound (sound(t0, t1) gives stereo samples) and describe the clip to the app."""
    from .audio import save_wav

    t0, t1, drop = cut(tl, i)
    y = np.array(sound(t0, t1), dtype=np.float32)
    lv = levels(y)
    a, b = int(0.25 * SR), int(1.2 * SR)
    y[:a] *= np.linspace(0, 1, a, dtype=np.float32)[:, None]
    y[-b:] *= np.linspace(1, 0, b, dtype=np.float32)[:, None] ** 2
    ident = secrets.token_hex(16)
    (root() / ident).mkdir(parents=True)
    save_wav(root() / ident / "sound.wav", y.T)
    x = tl["transitions"][i]
    keep = ("index", "title", "start", "end", "bpm", "key", "vibe", "genre", "bars", "bar_s", "phase0", "grid")
    return {"id": ident, "t0": t0, "seconds": len(y) / SR, "fps": FPS, "drop": drop,
            "frames": len(lv) // 24, "levels": base64.b64encode(lv).decode("ascii"),
            "decks": [{k: v for k, v in tl["decks"][n].items() if k in keep} for n in (x["a"], x["b"])],
            "transition": {k: x[k] for k in ("a", "b", "start", "end", "move")}, "folder": str(videos())}


def sweep(now: float | None = None) -> None:
    """Remove the work of clips that were never finished."""
    if root().is_dir():
        for d in root().iterdir():
            if d.is_dir() and _ID.fullmatch(d.name) and (now or time.time()) - d.stat().st_mtime > 6 * 3600:
                shutil.rmtree(d, ignore_errors=True)


def make(s, i: int, a: str = "", b: str = "") -> dict:
    """The transition number i of the set on the decks (a and b: the two songs the app means)."""
    from . import offline, serve

    with s.lock:
        if s.mix is None:
            raise ValueError("There is no set on the decks")
        mix, tl = s.mix, s._tl(s.mix)
    if not 0 <= i < len(tl["transitions"]):
        raise ValueError("That transition is not in this set any more")
    x = tl["transitions"][i]
    if (a and tl["decks"][x["a"]]["path"] != a) or (b and tl["decks"][x["b"]]["path"] != b):
        raise ValueError("The set changed. Open the clip again")
    serve.background_priority()
    sweep()

    def sound(t0, t1):
        for attempt in range(3):
            try:
                need = [k for k, d in enumerate(mix.decks) if serve._in_window(d, t0, t1)]
                return offline._chunk(mix.decks, {k: offline._prepare(s, k, mix.decks[k]) for k in need}, t0, t1)
            except FileNotFoundError:        # the live set dropped that render meanwhile: make it again
                if attempt == 2:
                    raise

    return build(tl, i, sound)


def write(ident, at, data) -> dict:
    f = _work(ident) / "video.h264"
    raw = base64.b64decode(data, validate=True) if isinstance(data, str) and len(data) <= PIECE_MAX * 4 // 3 + 4 else b""
    size = f.stat().st_size if f.exists() else 0
    if at == 0:
        size = 0
    if not raw or at != size or size + len(raw) > VIDEO_MAX:
        raise ValueError("The video did not arrive in order. Try again")
    with open(f, "ab" if at else "wb") as h:
        h.write(raw)
    return {"size": size + len(raw)}


def finish(ident, name: str, folder: str | None = None) -> dict:
    """Put picture and sound together in the folder, never over another file."""
    from .audio import _ffmpeg
    from .ytsource import safe_name

    w = _work(ident)
    to = Path(folder) if folder else videos()
    if not to.is_absolute():
        raise ValueError("Pick a folder for the clips in Settings")
    try:
        to.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise RuntimeError(f"Could not use the folder {to}. Pick another one in Settings") from e
    tmp = w / "clip.mp4"
    r = subprocess.run(
        [_ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "h264", "-framerate", str(FPS), "-i", str(w / "video.h264"),
         "-i", str(w / "sound.wav"), "-map", "0:v", "-map", "1:a",
         # Graphics cards disagree on timing and colour range; phones and social apps want this one.
         "-vf", f"setpts=N/({FPS}*TB),scale=out_range=tv:out_color_matrix=bt709,format=yuv420p", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-maxrate", "14M", "-bufsize", "28M",
         "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-shortest", "-y", str(tmp)],
        capture_output=True, text=True, errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    if r.returncode or not tmp.exists():
        raise RuntimeError("Could not put the video together: " + (r.stderr.strip().splitlines() or ["unknown error"])[-1][:200])
    base, n = safe_name(name or "MyDJ clip", 120), 1
    while True:
        out = to / (f"{base}.mp4" if n == 1 else f"{base} {n}.mp4")
        try:
            os.close(os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY))      # claim the name
            break
        except FileExistsError:
            n += 1
    try:
        shutil.copyfile(tmp, out)
    except OSError:
        out.unlink(missing_ok=True)
        raise RuntimeError("Could not save the clip. Is the disk full?") from None
    (w / "video.h264").unlink(missing_ok=True)
    tmp.unlink(missing_ok=True)
    return {"file": str(out), "size": out.stat().st_size}


def drop(ident) -> dict:
    shutil.rmtree(_work(ident), ignore_errors=True)
    return {}
