"""Track analysis: beat grid, tempo, key, loudness, per-bar energy and sections.

Everything a mix decision needs is computed once per file and cached as JSON, keyed
by a content fingerprint so renamed or moved files are not analysed twice.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

import librosa
import numpy as np
import pyloudnorm
from scipy.ndimage import gaussian_filter1d

from . import audio
from .keys import camelot, camelot_str, detect_key, key_name

ANALYSIS_VERSION = 4


@dataclass
class Segment:
    start_bar: int
    end_bar: int          # exclusive
    energy_db: float      # mean bar loudness relative to the track's loud level (0 = loudest)
    bass_db: float        # mean low-band loudness relative to the track's loud level
    harmonic_db: float    # mean tonal (non-drum) loudness, 150 Hz to 5 kHz, relative
    level: str            # "low", "mid" or "high": overall loudness
    density: str          # "sparse" (mostly drums, safe to layer over) or "full"


@dataclass
class TrackAnalysis:
    path: str
    fingerprint: str
    title: str
    duration: float
    bpm: float
    beat_stability: float          # coefficient of variation of beat intervals; < 0.02 is machine-tight
    beats: list[float]
    downbeats: list[float]
    key_pc: int
    key_mode: str
    key_confidence: float
    lufs: float
    bar_energy_db: list[float]     # per bar, relative to loud level
    bar_bass_db: list[float]
    bar_harmonic_db: list[float]   # tonal content per bar: melody, chords, vocals
    sections: list[Segment] = field(default_factory=list)
    version: int = ANALYSIS_VERSION

    # Convenience views -------------------------------------------------------
    @property
    def key(self) -> str:
        return key_name(self.key_pc, self.key_mode)

    @property
    def camelot(self) -> tuple[int, str]:
        return camelot(self.key_pc, self.key_mode)

    @property
    def camelot_str(self) -> str:
        return camelot_str(self.key_pc, self.key_mode)

    @property
    def n_bars(self) -> int:
        return max(0, len(self.downbeats) - 1)

    def bar_time(self, bar: int) -> float:
        return self.downbeats[bar]

    def bar_beat_index(self, bar: int) -> int:
        """Index into `beats` of the beat that starts the given bar."""
        t = self.downbeats[bar]
        return int(np.argmin(np.abs(np.asarray(self.beats) - t)))

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)

    @staticmethod
    def from_json(text: str) -> "TrackAnalysis":
        d = json.loads(text)
        d["sections"] = [Segment(**s) for s in d.get("sections", [])]
        return TrackAnalysis(**d)


# --------------------------------------------------------------------------- cache

def cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    d = Path(base) / "MyDJ" / "analysis"
    d.mkdir(parents=True, exist_ok=True)
    return d


def fingerprint(path: Path) -> str:
    """Hash of size plus the first and last MiB: cheap, and survives renames and moves."""
    size = path.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with path.open("rb") as f:
        h.update(f.read(1 << 20))
        if size > 2 << 20:
            f.seek(-(1 << 20), os.SEEK_END)
            h.update(f.read(1 << 20))
    return h.hexdigest()[:32]


# --------------------------------------------------------------------------- beats

_beat_model = None


def _beat_tracker():
    global _beat_model
    if _beat_model is None:
        from beat_this.inference import Audio2Beats
        import torch

        device = "cpu"           # small model; runs in the AI helper process (see gpu.py)
        _beat_model = Audio2Beats(checkpoint_path="final0", device=device, dbn=False)
    return _beat_model


def _beat_indices(beats: np.ndarray) -> np.ndarray:
    """Integer beat number for each detected beat, so missed beats leave gaps in the count."""
    ibi = np.diff(beats)
    med = np.median(ibi)
    steps = np.maximum(1, np.round(ibi / med)).astype(int)
    return np.concatenate([[0], np.cumsum(steps)])


def _onset_envelope(mono: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    hop = 128  # about 3 ms at 44.1 kHz: much finer than the beat model's 20 ms frames
    env = librosa.onset.onset_strength(y=mono, sr=sr, hop_length=hop, n_fft=1024)
    times = librosa.frames_to_time(np.arange(len(env)), sr=sr, hop_length=hop)
    return env, times


def _best_shift(grid: np.ndarray, env: np.ndarray, times: np.ndarray, radius: float = 0.03) -> float:
    shifts = np.arange(-radius, radius + 1e-9, 0.002)
    scores = [np.interp(grid + s, times, env).sum() for s in shifts]
    return float(shifts[int(np.argmax(scores))])


def _drop_swing_beats(beats: np.ndarray) -> np.ndarray:
    """Remove beats the model put on a swung offbeat (rap and trap hats).

    Such tracks show most beat gaps at exactly one period and the rest split into odd pieces
    (half, three quarters). Read as-is they look like a wandering live drummer and are never
    beatmatched. A beat is kept only if it sits on the pulse of its nearest clean beats; the
    holes this leaves are filled from the grid afterwards."""
    d = np.diff(beats)
    P = float(np.median(d))
    ok = np.abs(d / P - 1) < 0.03
    if np.mean(~ok) < 0.1 or ok.sum() < 12:
        return beats
    clean = np.zeros(len(beats), bool)
    clean[1:] |= ok
    clean[:-1] |= ok
    cb = beats[clean]
    keep = clean.copy()
    for i in np.flatnonzero(~clean):
        c = cb[int(np.argmin(np.abs(cb - beats[i])))]
        n = (beats[i] - c) / P
        keep[i] = abs(n - round(n)) < 0.12
    out = beats[keep]
    return out if len(out) >= 16 else beats


def _respace_breaks(beats: np.ndarray) -> np.ndarray:
    """Where the drums drop out, the model often slips in an extra beat and spreads the rest.
    A stretch between two clean parts that lasts a whole number of beats gets that many beats,
    evenly spaced, so a breakdown does not make a steady song look like a wandering one."""
    d = np.diff(beats)
    P = float(np.median(d))
    ok = np.abs(d / P - 1) < 0.03
    if ok.mean() < 0.6:
        return beats
    out, i, n = [beats[0]], 0, len(d)
    while i < n:
        if ok[i]:
            out.append(beats[i + 1])
            i += 1
            continue
        j = i
        while j < n and not ok[j]:
            j += 1
        a, e = beats[i], beats[j]          # clean beats on both sides of the stretch
        k = (e - a) / P
        if j < n and abs(k - round(k)) < 0.15 and round(k) >= 1:
            out.extend(a + (e - a) * np.arange(1, round(k) + 1) / round(k))
        else:
            out.extend(beats[i + 1:j + 1])
        i = j
    return np.asarray(out)


def _refine_grid(beats: np.ndarray, downbeats: np.ndarray, mono: np.ndarray, sr: int, duration: float):
    """Turn the model's frame-quantised beats into a precise grid.

    Machine-tight tracks get a single straight-line grid locked to the onsets. Tracks
    with real tempo drift keep their drift, with each beat snapped to its onset and
    the jitter smoothed out. Downbeats are forced onto one consistent bar phase.
    Returns (beats, downbeats, bpm, stability, is_constant).
    """
    beats = np.unique(np.round(beats, 4))
    if len(beats) < 16:
        raise ValueError("Too few beats detected; this track may have no steady pulse.")
    beats = _drop_swing_beats(beats)
    beats = _respace_breaks(beats)
    idx = _beat_indices(beats)
    A = np.vstack([np.ones_like(idx), idx]).T.astype(float)
    (t0, T), *_ = np.linalg.lstsq(A, beats, rcond=None)
    resid = beats - (t0 + T * idx)
    env, times = _onset_envelope(mono, sr)

    constant = float(np.std(resid)) < 0.015
    if constant:
        first = int(np.floor((0 - t0) / T)) + 1
        last = int(np.floor((duration - t0) / T))
        full_idx = np.arange(first, last + 1)
        grid = t0 + T * full_idx
        grid = grid + _best_shift(grid, env, times)
        grid = grid[(grid >= 0) & (grid < duration)]
        idx_full = np.round((grid - t0) / T).astype(int)
        stability = float(np.std(resid) / T)
    else:
        full_idx = np.arange(idx[0], idx[-1] + 1)
        grid = np.interp(full_idx, idx, beats)  # fill missed beats
        snapped = grid.copy()
        for i, b in enumerate(grid):
            sel = (times > b - 0.03) & (times < b + 0.03)
            if sel.any():
                snapped[i] = times[sel][np.argmax(env[sel])]
        # Smooth the jitter with a local linear fit over 9 beats.
        k = 4
        smooth_grid = snapped.copy()
        for i in range(len(snapped)):
            a, b = max(0, i - k), min(len(snapped), i + k + 1)
            p = np.polyfit(full_idx[a:b], snapped[a:b], 1)
            smooth_grid[i] = np.polyval(p, full_idx[i])
        grid = smooth_grid
        idx_full = full_idx
        T = float(np.median(np.diff(grid)))
        stability = float(np.std(np.diff(grid)) / T)

    # Downbeat phase: majority vote of the model's downbeats on the beat numbering.
    def beat_number(t: float) -> int:
        return int(idx_full[int(np.argmin(np.abs(grid - t)))])

    meter = 4
    if len(downbeats) >= 4:
        db_nums = np.array([beat_number(d) for d in downbeats])
        gaps = np.diff(db_nums)
        gaps = gaps[(gaps >= 2) & (gaps <= 7)]
        # Spurious or missed downbeats produce odd gaps, so only switch to 3/4 on
        # clear evidence. Everything else is treated as 4/4, like almost all dance music.
        if len(gaps) >= 8 and np.mean(gaps == 3) > 0.6:
            meter = 3
        phases, counts = np.unique(db_nums % meter, return_counts=True)
        phase = int(phases[np.argmax(counts)])
    else:
        phase = int(idx_full[0] % meter)
    db = grid[(idx_full % meter) == phase]
    return grid, db, 60.0 / T, stability, constant


# --------------------------------------------------------------------------- bars and sections

def _bar_features(mono: np.ndarray, sr: int, downbeats: np.ndarray):
    y = librosa.resample(mono, orig_sr=sr, target_sr=22050)
    sr2, hop = 22050, 1024   # bars last seconds: a 46 ms step is plenty and halves the work
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 2
    freqs = librosa.fft_frequencies(sr=sr2, n_fft=2048)
    total = S.sum(axis=0)
    low = S[freqs < 150].sum(axis=0)
    H, _ = librosa.decompose.hpss(S, kernel_size=17, margin=1.0)  # same ~0.8 s span as before
    tonal = H[(freqs >= 150) & (freqs < 5000)].sum(axis=0)
    mel = librosa.feature.melspectrogram(S=S, sr=sr2)
    mfcc = librosa.feature.mfcc(S=librosa.power_to_db(mel), n_mfcc=13)
    chroma = librosa.feature.chroma_stft(S=S, sr=sr2)
    frame_t = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr2, hop_length=hop)

    n_bars = len(downbeats) - 1
    energy = np.zeros(n_bars)
    bass = np.zeros(n_bars)
    harm = np.zeros(n_bars)
    feats = np.zeros((n_bars, 13 + 12 + 2))
    for i in range(n_bars):
        sel = (frame_t >= downbeats[i]) & (frame_t < downbeats[i + 1])
        if not sel.any():
            sel = np.zeros_like(sel)
            sel[min(np.searchsorted(frame_t, downbeats[i]), len(sel) - 1)] = True
        energy[i] = 10 * np.log10(total[sel].mean() + 1e-12)
        bass[i] = 10 * np.log10(low[sel].mean() + 1e-12)
        harm[i] = 10 * np.log10(tonal[sel].mean() + 1e-12)
        feats[i, :13] = mfcc[:, sel].mean(axis=1)
        feats[i, 13:25] = chroma[:, sel].mean(axis=1)
    loud_ref = np.percentile(energy, 95) if n_bars else 0.0
    bass_ref = np.percentile(bass, 95) if n_bars else 0.0
    harm_ref = np.percentile(harm, 95) if n_bars else 0.0
    energy -= loud_ref
    bass -= bass_ref
    harm -= harm_ref
    feats[:, 25] = energy / 10
    feats[:, 26] = bass / 10
    return energy, bass, harm, feats


def _novelty(feats: np.ndarray, energy: np.ndarray, w: int = 4) -> np.ndarray:
    n = len(feats)
    if n < 2 * w + 2:
        return np.zeros(n)
    F = (feats - feats.mean(0)) / (feats.std(0) + 1e-9)
    F /= np.linalg.norm(F, axis=1, keepdims=True) + 1e-9
    ssm = F @ F.T
    # Gaussian-tapered checkerboard kernel (Foote novelty).
    g = np.exp(-0.5 * (np.linspace(-1, 1, 2 * w) / 0.5) ** 2)
    taper = np.outer(g, g)
    sign = np.ones((2 * w, 2 * w))
    sign[:w, w:] = -1
    sign[w:, :w] = -1
    kernel = taper * sign
    nov = np.zeros(n)
    for i in range(w, n - w + 1):
        nov[i] = (ssm[i - w:i + w, i - w:i + w] * kernel).sum()
    nov = np.maximum(nov, 0)
    # Energy jumps matter a lot for DJ sections (drops, breakdowns).
    ej = np.zeros(n)
    for i in range(w, n - w + 1):
        ej[i] = abs(energy[i:i + w].mean() - energy[i - w:i].mean())
    if nov.max() > 0:
        nov /= nov.max()
    if ej.max() > 0:
        ej /= ej.max()
    return 0.5 * nov + 0.5 * ej


def _sections(energy: np.ndarray, bass: np.ndarray, harm: np.ndarray, feats: np.ndarray) -> list[Segment]:
    n = len(energy)
    if n == 0:
        return []
    nov = _novelty(feats, energy)
    bounds = {0, n}
    if nov.max() > 0:
        thr = nov.mean() + 0.5 * nov.std()
        cand = [i for i in range(2, n - 1) if nov[i] >= thr and nov[i] == nov[max(0, i - 4):i + 5].max()]
        for i in cand:
            # Prefer a nearby multiple of 4 bars: real phrases almost always start there.
            best = i
            for j in (i - 1, i + 1):
                if 0 < j < n and j % 4 == 0 and best % 4 != 0 and nov[j] >= 0.6 * nov[i]:
                    best = j
            bounds.add(best)
    edges = sorted(bounds)
    # Merge segments shorter than 4 bars into their neighbour.
    merged = [edges[0]]
    for e in edges[1:]:
        if e - merged[-1] < 4 and e != n:
            continue
        merged.append(e)
    if len(merged) >= 3 and merged[-1] - merged[-2] < 4:
        merged.pop(-2)
    segs = []
    for a, b in zip(merged[:-1], merged[1:]):
        e = float(np.mean(energy[a:b]))
        h = float(np.mean(harm[a:b]))
        level = "high" if e >= -3.0 else ("mid" if e >= -7.0 else "low")
        density = "sparse" if h < -12.0 else "full"
        segs.append(Segment(a, b, round(e, 2), round(float(np.mean(bass[a:b])), 2), round(h, 2), level, density))
    return segs


# --------------------------------------------------------------------------- entry points

def analyze_file(path: str | Path, use_cache: bool = True) -> TrackAnalysis:
    path = Path(path).resolve()
    fp = fingerprint(path)
    cache_file = cache_dir() / f"{fp}.json"
    if use_cache and cache_file.exists():
        try:
            ta = TrackAnalysis.from_json(cache_file.read_text(encoding="utf-8"))
            if ta.version == ANALYSIS_VERSION:
                ta.path = str(path)
                return ta
        except (ValueError, TypeError, KeyError):
            pass  # stale or corrupt cache entry: re-analyse

    x = audio.load(path)
    sr = audio.SR
    mono = audio.to_mono(x)

    # Beat tracking runs in the AI helper, which keeps PyTorch out of this process (see gpu.py).
    from . import gpu
    got = gpu.beats(mono) if sr == audio.SR else None
    raw_beats, raw_downbeats = got if got is not None else _beat_tracker()(mono, sr)
    beats, downbeats, bpm, stability, _ = _refine_grid(
        np.asarray(raw_beats), np.asarray(raw_downbeats), mono, sr, x.shape[1] / sr
    )

    # Key and bar features are independent and mostly run in numpy/scipy: do them side by side.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        key_job = ex.submit(detect_key, mono, sr)
        bars_job = ex.submit(_bar_features, mono, sr, downbeats)
        meter = pyloudnorm.Meter(sr)
        lufs = float(meter.integrated_loudness(x.T.astype(np.float64)))
        pc, mode, conf = key_job.result()
        energy, bass, harm, feats = bars_job.result()
    sections = _sections(energy, bass, harm, feats)

    ta = TrackAnalysis(
        path=str(path), fingerprint=fp, title=path.stem, duration=x.shape[1] / sr,
        bpm=round(bpm, 2), beat_stability=round(stability, 4),
        beats=[round(float(b), 4) for b in beats], downbeats=[round(float(d), 4) for d in downbeats],
        key_pc=pc, key_mode=mode, key_confidence=round(conf, 3), lufs=round(lufs, 2),
        bar_energy_db=[round(float(e), 2) for e in energy], bar_bass_db=[round(float(b), 2) for b in bass],
        bar_harmonic_db=[round(float(h), 2) for h in harm],
        sections=sections,
    )
    cache_file.write_text(ta.to_json(), encoding="utf-8")
    return ta


def smooth(v: list[float], sigma: float = 1.0) -> np.ndarray:
    return gaussian_filter1d(np.asarray(v, dtype=float), sigma) if len(v) else np.zeros(0)
