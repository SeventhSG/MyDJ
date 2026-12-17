"""Keyed one-shots from a sample pack the user installs: risers and booms in the song's key.

The pack lives in %LOCALAPPDATA%/MyDJ/sounds/fx/, one WAV per root note, the root at the end of
the file name ("Riser Deep Breath Major_Minor F#_Gb.wav", "Ping Boom Major_Minor C.wav"). Nothing
of it ships with MyDJ: without the folder the built-in synth riser and boom play as before.

A riser is cut so its climax lands on the end of its slot (B's drop); a boom is placed so its
hit lands on the slot's start (the one). Levels follow the synth sound they replace, which is
already balanced against the music.
"""
from __future__ import annotations

import math
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np

NOTES = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6,
         "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
KINDS = {"riser": re.compile(r"riser", re.I), "impact": re.compile(r"boom|impact", re.I)}
C1_HZ = 32.703


def folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "MyDJ" / "sounds" / "fx"


def pitch_class(hz: float) -> int | None:
    """A root note in Hz (as remix._root_hz gives it) to 0..11, C = 0. None when unknown."""
    if not hz or hz <= 0:
        return None
    return int(round(12 * math.log2(hz / C1_HZ))) % 12


def _root(name: str) -> int | None:
    m = re.search(r"\s([A-G](?:#|b)?)(?:_([A-G](?:#|b)?))?$", Path(name).stem)
    return NOTES.get(m.group(1)) if m else None


@lru_cache(maxsize=1)
def _index(stamp: float) -> dict:
    """{kind: {pitch class: path}} for the installed pack. stamp: the folder's mtime."""
    out: dict[str, dict[int, Path]] = {k: {} for k in KINDS}
    root = folder()
    if not root.is_dir():
        return out
    for f in root.rglob("*.wav"):
        if f.name.startswith("._"):
            continue
        pc = _root(f.name)
        for kind, pat in KINDS.items():
            if pc is not None and pat.search(f.name):
                out[kind].setdefault(pc, f)
    return out


@lru_cache(maxsize=32)
def _load(path: str, sr: int) -> tuple[np.ndarray, int, int]:
    """(stereo float32 at sr, attack sample, climax sample)."""
    import soundfile as sf

    y, file_sr = sf.read(path, always_2d=True, dtype="float32")
    y = y.T
    if y.shape[0] == 1:
        y = np.vstack([y, y])
    y = y[:2]
    if file_sr != sr:
        from scipy.signal import resample_poly

        g = math.gcd(int(file_sr), int(sr))
        y = resample_poly(y, sr // g, int(file_sr) // g, axis=1).astype(np.float32)
    m = np.abs(y).max(0)
    env = np.convolve(m, np.ones(max(1, sr // 20)) / max(1, sr // 20), "same")   # 50 ms
    peak = int(np.argmax(env))
    attack = int(np.nonzero(env[:peak + 1] >= 0.5 * env[peak])[0][0])
    return y, attack, peak


def _rms(y: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(y)))) if y.size else 0.0


def render(kind: str, dur: float, hz: float, like: np.ndarray, sr: int) -> np.ndarray | None:
    """The pack's sound for a riser or impact platter of dur seconds, or None (use the synth).
    like: the synth sound it replaces, whose loudness it takes."""
    pc = pitch_class(hz)
    if kind not in KINDS or pc is None:
        return None
    try:
        path = _index(folder().stat().st_mtime if folder().is_dir() else 0.0)[kind].get(pc)
        if path is None:
            return None
        y, attack, peak = _load(str(path), sr)
    except Exception:  # noqa: BLE001 - a bad file must never stop a render: the synth plays
        return None
    n = int(round(dur * sr))
    if n <= 0:
        return None
    out = np.zeros((2, n), np.float32)
    if kind == "riser":
        # The climax on the slot's end; whatever came before it fills the slot.
        a = max(0, peak - n)
        seg = y[:, a:peak]
        out[:, n - seg.shape[1]:] = seg
        f = min(n, int(0.01 * sr))
        out[:, n - f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
    else:
        # The hit on the slot's start, ringing on for the slot.
        seg = y[:, attack:attack + n]
        out[:, :seg.shape[1]] = seg
        f = min(n, int(0.25 * sr))
        out[:, n - f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
    ref, got = _rms(like), _rms(out)
    if ref <= 0 or got <= 0:
        return None
    return (out * (ref / got)).astype(np.float32)
