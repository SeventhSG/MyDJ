"""The soundboard: short one-shot sounds (horns, sirens, booms) fired over the music.

Sounds live in %LOCALAPPDATA%/MyDJ/sounds: any audio file put there shows up as a pad. MyDJ makes
three of its own the first time (a horn, a siren and a sub boom), so the board is never empty and
the app never ships someone else's recordings.

Each sound is decoded to interleaved stereo float32 at RATE, its leading silence trimmed, cut to
MAX_S and levelled so every pad hits about as hard, then handed to the audio core as a file.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

import numpy as np

RATE = 44_100
MAX_S = 12.0
PEAK = 0.7              # every pad peaks here; the music dips 3 dB under it in the audio core
EXTS = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".aiff", ".aif"}
# What a pad is, from its file name: the deck uses this to pick a colour and an icon, and MyDJ
# (later) to pick a sound that suits the genre.
KINDS = (("horn", "horn"), ("siren", "siren"), ("boom", "boom"), ("impact", "boom"), ("explo", "boom"),
         ("cymbal", "sweep"), ("riser", "sweep"), ("sweep", "sweep"), ("crowd", "crowd"), ("cheer", "crowd"),
         ("laser", "laser"), ("zap", "laser"), ("whistle", "whistle"), ("scratch", "scratch"),
         ("rewind", "rewind"), ("clap", "crowd"), ("shout", "shout"), ("hey", "shout"))


def sounds_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "sounds"


def _kind(name: str) -> str:
    n = name.lower()
    return next((k for key, k in KINDS if key in n), "other")


def _pretty(stem: str) -> str:
    s = re.sub(r"[_\-]+", " ", stem).strip()
    s = re.sub(r"\s+", " ", s)
    return (s[:1].upper() + s[1:])[:28] or stem


# ---- MyDJ's own sounds, made in code -----------------------------------------------------------

def _env(n: int, attack: float, release: float) -> np.ndarray:
    t = np.arange(n) / RATE
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    r = np.clip((n / RATE - t) / max(release, 1e-4), 0, 1)
    return a * r


def _horn() -> np.ndarray:
    """The reggae air horn: three stabs and a long one, a brassy saw stack bending up a little."""
    out = []
    for dur in (0.13, 0.13, 0.13, 0.6):
        n = int(dur * RATE)
        t = np.arange(n) / RATE
        f = 415.0 * (1 + 0.03 * np.minimum(t / 0.05, 1))
        ph = 2 * np.pi * np.cumsum(f) / RATE
        y = sum(((ph * k / (2 * np.pi)) % 1.0 * 2 - 1) / k ** 0.8 for k in (1, 1.5, 2.0, 3.0))
        y = np.tanh(1.8 * y) * _env(n, 0.006, 0.03)
        out += [y, np.zeros(int(0.05 * RATE))]
    return np.concatenate(out)


def _siren() -> np.ndarray:
    """A dub siren: a square wave whose pitch wobbles up and down, rising over two seconds."""
    n = int(2.2 * RATE)
    t = np.arange(n) / RATE
    f = 600 + 200 * t + 260 * np.sin(2 * np.pi * 3.2 * t)
    y = np.sign(np.sin(2 * np.pi * np.cumsum(f) / RATE)) * 0.5
    return y * _env(n, 0.01, 0.25)


def _boom() -> np.ndarray:
    """A sub boom: a sine falling from 120 to 38 Hz with a soft click on top, two seconds."""
    n = int(2.0 * RATE)
    t = np.arange(n) / RATE
    f = 38 + 82 * np.exp(-t / 0.08)
    y = np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-t / 0.7)
    rng = np.random.default_rng(7)
    y[: int(0.01 * RATE)] += rng.normal(0, 0.3, int(0.01 * RATE)) * np.linspace(1, 0, int(0.01 * RATE))
    return np.tanh(1.5 * y) * _env(n, 0.002, 0.3)


OWN = {"MyDJ horn.wav": _horn, "MyDJ siren.wav": _siren, "MyDJ boom.wav": _boom}


def _ensure_own(d: Path) -> None:
    import soundfile as sf

    d.mkdir(parents=True, exist_ok=True)
    mark = d / ".made"
    if mark.exists():
        return                       # made once; a deleted one stays deleted
    for name, make in OWN.items():
        y = make().astype(np.float32)
        y = y / max(1e-6, float(np.abs(y).max())) * 0.9
        sf.write(d / name, np.stack([y, y], axis=1), RATE)
    mark.write_text("MyDJ made its own sounds here once. Delete one and it stays deleted.\n", encoding="utf-8")


# ---- the board ---------------------------------------------------------------------------------

def board() -> dict:
    d = sounds_dir()
    _ensure_own(d)
    items = []
    for f in sorted(d.iterdir(), key=lambda p: (not p.name.startswith("MyDJ "), p.name.lower())):
        if f.is_file() and f.suffix.lower() in EXTS:
            items.append({"id": f.name, "name": _pretty(f.stem), "kind": _kind(f.stem)})
    return {"sounds": items, "folder": str(d)}


def _path(sound_id: str) -> Path:
    """A sound by its file name, only from the sounds folder (never a path from the caller)."""
    name = Path(str(sound_id)).name
    f = sounds_dir() / name
    if name != str(sound_id) or f.suffix.lower() not in EXTS or not f.is_file():
        raise ValueError(f"No sound called {sound_id!r} in the sounds folder")
    return f


def decode(sound_id: str, out_dir: Path) -> dict:
    """Decode a sound for the audio core. Returns {path, seconds} of a raw stereo f32 file."""
    from .audio import _ffmpeg

    f = _path(sound_id)
    proc = subprocess.run(
        [_ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-i", f"file:{f.resolve()}",
         "-vn", "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2", "-ar", str(RATE), "-t", str(MAX_S), "pipe:1"],
        capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Could not read {f.name}")
    y = np.frombuffer(proc.stdout, dtype=np.float32).reshape(-1, 2)
    loud = np.flatnonzero(np.abs(y).max(axis=1) > 0.01)
    if loud.size == 0:
        raise RuntimeError(f"{f.name} is silent")
    y = y[max(0, loud[0] - int(0.002 * RATE)):]                # hit the moment the pad is pressed
    y = y * (PEAK / max(1e-6, float(np.abs(y).max())))
    n_fade = min(len(y), int(0.02 * RATE))                       # no click if the file was cut short
    y[-n_fade:] *= np.linspace(1, 0, n_fade)[:, None]
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"sfx_{int(time.time() * 1000)}_{os.getpid()}.f32"
    np.ascontiguousarray(y, dtype=np.float32).tofile(out)
    return {"path": str(out), "seconds": round(len(y) / RATE, 2), "rate": RATE}
