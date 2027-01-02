"""The soundboard: short one-shot sounds (horns, sirens, booms) fired over the music.

Sounds live in %LOCALAPPDATA%/MyDJ/sounds: any audio file put there shows up as a pad. MyDJ makes
three of its own the first time (a horn, a siren and a sub boom) and puts the recordings it ships
beside them (sounds/ in this package: public domain only, see the credits file there). Each comes
once: a sound the user deletes stays deleted, and a file of theirs is never written over.

Each sound is decoded to interleaved stereo float32 at RATE, its leading silence trimmed, cut to
MAX_S and levelled so every pad hits about as hard, then handed to the audio core as a file.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np

RATE = 44_100
MAX_S = 12.0
PEAK = 0.7
MAX_RMS = 0.22          # ceiling for a sustained 100 ms hit, about -13 dBFS
EXTS = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".aiff", ".aif"}
# What a pad is, from its file name: the deck uses this to pick a colour and an icon, and MyDJ
# (later) to pick a sound that suits the genre.
KINDS = (*((word, "meme") for word in ("fahh", "bruh", "oh no", "deep boom", "vine boom", "trombone", "cricket", "rimshot",
                                       "buzzer", "right ding", "boing", "dun dun", "slide whistle")),
         ("horn", "horn"), ("siren", "siren"), ("boom", "boom"), ("impact", "boom"), ("explo", "boom"),
         ("cymbal", "sweep"), ("riser", "sweep"), ("sweep", "sweep"), ("crowd", "crowd"), ("cheer", "crowd"),
         ("laser", "laser"), ("zap", "laser"), ("whistle", "whistle"), ("scratch", "scratch"),
         ("rewind", "rewind"), ("applause", "crowd"), ("shout", "shout"), ("hey", "shout"),
         ("vinyl", "scratch"), ("swoosh", "sweep"),
         *((word, "percussion") for word in ("clap", "snap", "kick", "snare", "conga", "tambourine")))

# Keep familiar recordings on the first twelve keys as more files are added.
HOT = ("Air horn", "Group hey", "Woo yeah shout", "Crowd cheer",
       "Hand clap", "Finger snap", "Live kick", "Live snare",
       "Record scratch", "Vinyl stop", "Dub siren", "Sub drop boom")


_setup = threading.Lock()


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


PACK = Path(__file__).parent / "sounds"


def _ensure_pack(d: Path) -> None:
    """Copy the shipped sounds that this PC has not had yet. ".pack" lists the ones it had."""
    if not PACK.is_dir():
        return
    mark = d / ".pack"
    try:
        had = set(mark.read_text(encoding="utf-8").splitlines())
    except (OSError, ValueError):
        had = set()
    new = [f for f in sorted(PACK.iterdir()) if f.is_file() and f.name not in had]
    if not new:
        return
    have = {p.name.casefold() for p in d.iterdir()}
    for f in new:
        if f.name.casefold() not in have:
            tmp = d / (f.name + ".part")
            try:
                shutil.copyfile(f, tmp)
                tmp.replace(d / f.name)
            except OSError as e:             # a full disk: the rest comes next time
                tmp.unlink(missing_ok=True)
                print(f"soundboard: could not add {f.name}: {e}", file=sys.stderr, flush=True)
                continue
        had.add(f.name)
    mark.write_text("\n".join(sorted(had)) + "\n", encoding="utf-8")


# ---- the board ---------------------------------------------------------------------------------

def board() -> dict:
    d = sounds_dir()
    with _setup:                     # the soundboard and the automatic sounds ask at the same time
        try:
            _ensure_own(d)
            _ensure_pack(d)
        except OSError as e:
            print(f"soundboard: could not add MyDJ's sounds: {e}", file=sys.stderr, flush=True)
            d.mkdir(parents=True, exist_ok=True)
    items = []
    ranks = {name.casefold(): i for i, name in enumerate(HOT)}
    for f in sorted(d.iterdir(), key=lambda p: (p.name in OWN, ranks.get(p.stem.casefold(), len(HOT)), p.name.lower())):
        if f.is_file() and not f.is_symlink() and f.suffix.lower() in EXTS:
            items.append({"id": f.name, "name": _pretty(f.stem), "kind": _kind(f.stem)})
    return {"sounds": items, "folder": str(d)}


def _path(sound_id: str) -> Path:
    """A sound by its file name, only from the sounds folder (never a path from the caller)."""
    name = Path(str(sound_id)).name
    f = sounds_dir() / name
    if (name != str(sound_id) or ":" in name or f.suffix.lower() not in EXTS or not f.is_file()
            or f.is_symlink() or f.resolve().parent != sounds_dir().resolve()):
        raise ValueError(f"No sound called {sound_id!r} in the sounds folder")
    return f


def loud_end(y: np.ndarray) -> float:
    """Seconds into a decoded sound where it is over for the ear: the end of the last 50 ms that
    still have half the strength of its loudest ones. A riser climbs to that point and only rings
    out after it, so that point, not the end of the file, belongs on the beat it leads to."""
    n = min(len(y), RATE // 20)
    power = np.concatenate(([0.0], np.cumsum(np.mean(y * y, axis=1), dtype=np.float64)))
    rms = np.sqrt(np.maximum(0.0, power[n:] - power[:-n]) / n)
    return float(np.flatnonzero(rms >= 0.5 * rms.max())[-1] + n) / RATE


def decode(sound_id: str, out_dir: Path) -> dict:
    """Decode a sound for the audio core. Returns {path, seconds, rate, end} of a raw stereo f32 file."""
    from .audio import _ffmpeg

    f = _path(sound_id)
    proc = subprocess.run(
        [_ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file",
         "-format_whitelist", "mp3,wav,ogg,flac,mov,aac,aiff", "-i", f"file:{f.resolve()}",
         "-vn", "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2", "-ar", str(RATE), "-t", str(MAX_S), "pipe:1"],
        capture_output=True, check=False, timeout=15)
    if proc.returncode != 0:
        raise RuntimeError(f"Could not read {f.name}")
    y = np.frombuffer(proc.stdout, dtype=np.float32).reshape(-1, 2)
    if not np.isfinite(y).all():
        raise RuntimeError(f"{f.name} contains invalid samples")
    level = np.abs(y).max(axis=1)
    peak = float(level.max(initial=0))
    loud = np.flatnonzero(level > max(1e-5, peak * 0.01))
    if peak <= 0.01 or loud.size == 0:
        raise RuntimeError(f"{f.name} is silent")
    # Leave room for the attack and decay. Silent padding would keep the music ducked.
    y = y[max(0, loud[0] - int(0.002 * RATE)):loud[-1] + int(0.15 * RATE)]
    y = y * (PEAK / peak)
    # Sliding RMS catches sustained horns and sirens without flattening drum transients.
    window = min(len(y), RATE // 10)
    power = np.concatenate(([0.0], np.cumsum(np.mean(y * y, axis=1), dtype=np.float64)))
    rms = np.sqrt(np.max(power[window:] - power[:-window]) / window)
    ceiling = 0.12 if _kind(f.stem) == "whistle" else MAX_RMS
    if rms > ceiling:
        y *= ceiling / rms
    n_fade = min(len(y), int(0.02 * RATE))                       # no click if the file was cut short
    y[-n_fade:] *= np.linspace(1, 0, n_fade)[:, None]
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out_dir, prefix="sfx_", suffix=".f32", delete=False) as out:
        np.ascontiguousarray(y, dtype=np.float32).tofile(out)
    return {"path": out.name, "seconds": round(len(y) / RATE, 2), "rate": RATE, "end": round(loud_end(y), 3)}
