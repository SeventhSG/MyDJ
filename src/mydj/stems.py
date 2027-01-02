"""Stem separation with Demucs (htdemucs), cached per track.

The vocal and drum stems are stored (one split gives both). The instrumental is the original
minus the vocals, and "the rest" is the instrumental minus the drums, which keeps the cache at
roughly 50 MB per track instead of 100+ MB for four stems.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio, onnxrt
from .analysis import fingerprint

def stems_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    d = Path(base) / "MyDJ" / "stems"
    d.mkdir(parents=True, exist_ok=True)
    return d


def vocals_path(track_path: str | Path) -> Path:
    return stems_dir() / f"{fingerprint(Path(track_path).resolve())}_vocals.flac"


def drums_path(track_path: str | Path) -> Path:
    return stems_dir() / f"{fingerprint(Path(track_path).resolve())}_drums.flac"


def _read(path: Path, n: int) -> np.ndarray | None:
    if not path.exists():
        return None
    try:
        v, sr = sf.read(str(path), dtype="float32", always_2d=True)
    except Exception:  # damaged cache file: separate again
        return None
    if sr != audio.SR or abs(v.shape[0] - n) > 1:
        return None
    return _fit(v.T, n)


def _write(path: Path, v: np.ndarray) -> None:
    tmp = path.with_name(path.stem + ".tmp.flac")
    try:
        sf.write(str(tmp), np.clip(v.T, -1, 1), audio.SR, subtype="PCM_16", format="FLAC")
        tmp.replace(path)  # never leave a half-written stem behind if the disk fills up
    except Exception as e:
        tmp.unlink(missing_ok=True)
        if shutil.disk_usage(path.parent).free < v.nbytes:      # libsndfile only says "System error"
            from . import gpu
            raise gpu.disk_full(path.parent.resolve()) from e
        raise


_path_locks: dict[str, threading.Lock] = {}
_path_locks_guard = threading.Lock()


def _locked(track_path, fn):
    """One split per song at a time: a second caller (the learner catching up with a prefetch)
    waits and then reads the cache instead of splitting the song twice."""
    key = str(Path(track_path).resolve())
    with _path_locks_guard:
        lk = _path_locks.setdefault(key, threading.Lock())
    with lk:
        return fn()


def separate_vocals(track_path: str | Path, x: np.ndarray | None = None, use_cache: bool = True) -> np.ndarray:
    """Return the vocal stem, shape (2, samples) float32 at audio.SR, aligned with audio.load()."""
    return _locked(track_path, lambda: _stems(track_path, x, use_cache, need_drums=False)[0])


def separate_drums(track_path: str | Path, x: np.ndarray | None = None) -> np.ndarray:
    """Return the drum stem, like separate_vocals. Splits the song if it has no drum stem yet
    (songs learned before drums were kept)."""
    return _locked(track_path, lambda: _stems(track_path, x, True, need_drums=True)[1])


def has_drums(track_path: str | Path) -> bool:
    return drums_path(track_path).exists()


def _stems(track_path, x, use_cache: bool, need_drums: bool):
    vp, dp = vocals_path(track_path), drums_path(track_path)
    if x is None:
        x = audio.load(track_path)
    n = x.shape[1]
    if use_cache:
        v = _read(vp, n)
        dr = _read(dp, n) if need_drums else None
        if v is not None and (dr is not None or not need_drums):
            return v, dr

    # The AI helper splits the song (on the graphics card if there is one), so this process never
    # holds the model; only if the helper keeps failing does the split happen here, on the CPU.
    from . import gpu
    y = gpu.separate(x, str(track_path))
    if y is None:
        y = gpu.here(onnxrt.separate, x)
    v, dr = y[:2], y[2:4]
    _write(vp, v)
    _write(dp, dr)
    return _fit(v, n), _fit(dr, n)


def _fit(v: np.ndarray, n: int) -> np.ndarray:
    if v.shape[1] >= n:
        return v[:, :n]
    return np.pad(v, ((0, 0), (0, n - v.shape[1])))


def main() -> None:
    """Separate every track in the given folders: uv run python -m mydj.stems <folder>.
    With --drums, only songs without a drum stem yet are split (to fill in older songs)."""
    import sys

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # titles in any script
    only_drums = "--drums" in sys.argv
    files = []
    for p in (Path(a) for a in sys.argv[1:] if not a.startswith("--")):
        files.extend(audio.find_audio_files(p) if p.is_dir() else [p])
    for i, f in enumerate(files, 1):
        t0 = time.time()
        if only_drums:
            if has_drums(f) or not vocals_path(f).exists():
                continue
            separate_drums(f)
            print(f"[{i}/{len(files)}] {f.stem}: drums ({time.time() - t0:.0f}s)", flush=True)
            continue
        v = separate_vocals(f)
        rms = 20 * np.log10(np.sqrt(np.mean(v ** 2)) + 1e-9)
        print(f"[{i}/{len(files)}] {f.stem}: vocals {rms:.1f} dBFS rms ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
