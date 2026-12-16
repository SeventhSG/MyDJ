"""Fine loudness for the deck waveform: about 43 points a second, overall and per band.

The analysis keeps one value per bar, which draws a flat wave: inside a section every bar is
nearly the same. This measures the song itself (low under 200 Hz, mids to 2 kHz, highs above),
caches it next to the analysis and hands it to the deck. It runs in the background so a set
never waits for it; until a song is done the deck draws its per-bar picture.
"""

from __future__ import annotations

import os
import sys
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .analysis import cache_dir, fingerprint

SR = 11025
HOP = 128             # about 86 points a second: about one per pixel on the deck, so columns differ
N_FFT = 512           # a 46 ms window: a longer one smooths every drum hit into a flat block
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="finewave")
_pending: set[str] = set()
_lock = threading.Lock()
_mem: OrderedDict[Path, np.ndarray] = OrderedDict()
_paths: dict[tuple[str, int, int], Path] = {}   # (file, size, mtime) -> cache file: fingerprint reads 2 MiB
_failed: dict[str, int] = {}                     # file -> failed measurements (stops at MAX_TRIES)
MAX_TRIES = 2


_swept = False


def _sweep_old_versions() -> None:
    """Delete fine waves in an older format once per run: they are never read again."""
    global _swept
    if _swept:
        return
    _swept = True
    for old in ("wave", "wave2", "wave3", "wave4", "wave5"):
        for f in cache_dir().glob(f"*.{old}.npy"):
            try:
                f.unlink()
            except OSError:
                pass


def _path_for(path: str) -> Path:
    st = Path(path).stat()
    key = (path, st.st_size, st.st_mtime_ns)
    p = _paths.get(key)
    if p is None:
        _sweep_old_versions()
        p = cache_dir() / f"{fingerprint(Path(path))}.wave6.npy"
        if len(_paths) > 512:
            _paths.clear()
        _paths[key] = p
    return p


def _remember(cache_path: Path, arr: np.ndarray) -> None:
    with _lock:
        _mem[cache_path] = arr
        _mem.move_to_end(cache_path)
        if len(_mem) > 8:
            _mem.popitem(last=False)


def _features(y: np.ndarray) -> np.ndarray:
    import librosa

    channels = np.atleast_2d(y)
    if not channels.shape[-1]:
        return np.empty((0, 5), dtype=np.float32)
    power = sum(np.abs(librosa.stft(channel, n_fft=N_FFT, hop_length=HOP)) ** 2 for channel in channels)
    power /= len(channels)
    frequencies = librosa.fft_frequencies(sr=SR, n_fft=N_FFT)
    total = power.sum(axis=0)
    times = librosa.frames_to_time(np.arange(len(total)), sr=SR, hop_length=HOP)
    bands = [
        power[frequencies < 200].sum(axis=0),
        power[(frequencies >= 200) & (frequencies < 2000)].sum(axis=0),
        power[frequencies >= 2000].sum(axis=0),
    ]
    peak = np.max(np.abs(channels), axis=0)
    needed = len(times) * HOP
    peak = np.pad(peak, (HOP // 2, max(0, needed - len(peak) - HOP // 2)))
    peak = peak[:needed].reshape(-1, HOP).max(axis=1)
    rms = np.sqrt(total)
    amp = 0.7 * rms / (np.percentile(rms, 99.5) + 1e-12) + 0.3 * peak / (np.percentile(peak, 99.5) + 1e-12)
    return np.stack([times, amp, *(band / (total + 1e-12) for band in bands)], axis=1).astype(np.float32)


def _measure(path: str, cache_path: Path) -> None:
    try:
        import librosa
        y, _ = librosa.load(path, sr=SR, mono=False)
        arr = _features(y)
        tmp = cache_path.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            np.save(f, arr)
        os.replace(tmp, cache_path)    # whole file or nothing: a crash cannot leave half a wave
        _remember(cache_path, arr)
    except Exception as e:  # drawing data must never break playback
        with _lock:
            _failed[path] = _failed.get(path, 0) + 1
        print(f"finewave failed for {path}: {e}", file=sys.stderr)
    finally:
        with _lock:
            _pending.discard(path)


def get(path: str) -> np.ndarray | None:
    """The cached fine wave, or None while it is being measured (it starts measuring then)."""
    try:
        p = _path_for(path)
    except OSError:
        return None
    with _lock:
        if p in _mem:
            _mem.move_to_end(p)
            return _mem[p]
    try:
        arr = np.load(p, allow_pickle=False)
        if arr.ndim == 2 and arr.shape[1] == 5:
            _remember(p, arr)
            return arr
    except (OSError, ValueError):
        pass
    with _lock:
        if path not in _pending and len(_pending) < 4 and _failed.get(path, 0) < MAX_TRIES:
            _pending.add(path)
            _pool.submit(_measure, path, p)
    return None


def for_deck(path: str, in_start: float, in_end: float, to_global) -> list[list[float]]:
    """Rows [set time, amplitude 0..1, low share, mid share, high share]."""
    arr = get(path)
    if arr is None:
        return []
    m = (arr[:, 0] >= in_start) & (arr[:, 0] <= in_end)
    if not m.any():
        return []
    sub = arr[m].astype(np.float64)   # float32 rounds to 0.12300000339746475 in JSON: 5x the payload
    g = np.asarray(to_global(sub[:, 0].tolist()), dtype=float)
    lv = np.clip(sub[:, 1:], 0.0, 1.0)
    # Time and level to 3 decimals, band shares to 2 (only drawn as colour): a smaller payload.
    return np.column_stack([np.round(g, 3), np.round(lv[:, :1], 3), np.round(lv[:, 1:], 2)]).tolist()
