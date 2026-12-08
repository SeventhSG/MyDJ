"""Vocal activity map from a separated vocal stem.

Turns a Demucs vocal stem into "when is someone singing or rapping": per-beat and
per-bar activity plus a list of vocal lines. The planner uses it to transition between
lines and to never overlap two vocals.
"""

from __future__ import annotations

import bisect
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .analysis import TrackAnalysis

VOCALMAP_VERSION = 4

HOP = 512
WIN = 1024
ENTER_DB = 16.0        # a line starts when the level rises above ref - 16 dB
EXIT_DB = 20.0         # and ends when it falls below ref - 20 dB (hysteresis)
REF_PERCENTILE = 95.0
MIN_REF_DB = -50.0     # stems quieter than this at the 95th percentile hold no vocals
MERGE_GAP = 0.15       # dense rap only pauses 0.15-0.5 s between phrases; shorter gaps are word gaps
BREAK_GAP = 0.08      # a gap this long between activity is a legal swap point
BREAK_DIP_DB = 10.0    # or a dip this far below the local (about 1 s) level...
BREAK_DIP_MIN = 0.06   # ...lasting at least this long
BREAK_CONTEXT = 1.0    # seconds of context for the local level
PHRASE_GAP = 0.2       # a pause this long is a real phrase boundary (not a breath between words)
PHRASE_DIP_DB = 15.0   # or a dip this deep...
PHRASE_DIP_MIN = 0.15  # ...lasting this long
MIN_LINE = 0.25        # blips shorter than this are bleed, not vocals


@dataclass
class VocalLine:
    start: float
    end: float
    start_beat: int
    end_beat: int


@dataclass
class VocalMap:
    beat_activity: list[float]
    bar_activity: list[float]
    lines: list[VocalLine] = field(default_factory=list)
    ref_db: float = -120.0
    breaks: list[float] = field(default_factory=list)
    # Real phrase boundaries: (phrase end, next phrase start) pairs, track seconds.
    phrases: list[tuple[float, float]] = field(default_factory=list)
    version: int = VOCALMAP_VERSION

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "VocalMap":
        return VocalMap(
            beat_activity=[float(v) for v in d["beat_activity"]],
            bar_activity=[float(v) for v in d["bar_activity"]],
            lines=[VocalLine(**ln) for ln in d.get("lines", [])],
            ref_db=float(d.get("ref_db", -120.0)),
            breaks=[float(b) for b in d.get("breaks", [])],
            phrases=[(float(a), float(b)) for a, b in d.get("phrases", [])],
            version=int(d.get("version", VOCALMAP_VERSION)),
        )


# --------------------------------------------------------------------------- envelope

def _frame_db(mono: np.ndarray) -> np.ndarray:
    """RMS in dBFS per frame, frames centred on i * HOP."""
    n = mono.shape[0]
    pad = WIN // 2
    p = np.pad(mono.astype(np.float64), (pad, pad + HOP))
    c = np.concatenate([[0.0], np.cumsum(p * p)])
    n_frames = n // HOP + 1
    starts = np.arange(n_frames) * HOP
    e = (c[starts + WIN] - c[starts]) / WIN
    return 10.0 * np.log10(np.maximum(e, 1e-12))


def _smooth(db: np.ndarray, k: int = 3) -> np.ndarray:
    if len(db) < k:
        return db
    return np.convolve(np.pad(db, (k // 2, k // 2), mode="edge"), np.ones(k) / k, mode="valid")


def _hysteresis(db: np.ndarray, hi: float, lo: float) -> np.ndarray:
    """Boolean mask: on when db > hi, stays on while db > lo."""
    on = np.zeros(len(db), dtype=bool)
    state = False
    for i, v in enumerate(db):
        if state:
            if v < lo:
                state = False
        elif v > hi:
            state = True
        on[i] = state
    return on


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(start, end_exclusive) of each True run."""
    if not mask.any():
        return []
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


# --------------------------------------------------------------------------- analysis

def _empty(ta: TrackAnalysis, ref_db: float) -> VocalMap:
    return VocalMap(beat_activity=[0.0] * len(ta.beats), bar_activity=[0.0] * ta.n_bars,
                    lines=[], ref_db=float(ref_db))


def _beat_index_at_or_before(beats: np.ndarray, t: float) -> int:
    if len(beats) == 0:
        return 0
    return int(max(0, np.searchsorted(beats, t + 1e-6, side="right") - 1))


def _beat_index_at_or_after(beats: np.ndarray, t: float) -> int:
    if len(beats) == 0:
        return 0
    return int(min(len(beats) - 1, np.searchsorted(beats, t - 1e-6, side="left")))


def _interval_activity(lines: list[tuple[float, float]], edges: np.ndarray) -> list[float]:
    """Share of each [edges[i], edges[i+1]] covered by lines. Returns len(edges) values for
    beats (last interval extends one median step past the final beat) via the caller."""
    out = np.zeros(len(edges) - 1)
    for s, e in lines:
        i0 = max(0, int(np.searchsorted(edges, s, side="right")) - 1)
        i = i0
        while i < len(out) and edges[i] < e:
            ov = min(e, edges[i + 1]) - max(s, edges[i])
            if ov > 0:
                out[i] += ov / max(edges[i + 1] - edges[i], 1e-9)
            i += 1
    return np.clip(out, 0.0, 1.0).tolist()


def _find_breaks(db: np.ndarray, on: np.ndarray, lines: list[tuple[float, float]], hop_s: float,
                 duration: float) -> list[float]:
    """Swap points: centres of gaps >= BREAK_GAP in the hysteresis mask, centres of dips >=
    BREAK_DIP_DB below the local level lasting >= BREAK_DIP_MIN, and gaps between lines."""
    from scipy.ndimage import median_filter

    out: list[float] = []
    for s, e in _runs(~on):
        if s == 0 or e >= len(on):
            continue  # leading and trailing silence are not between activity
        if (e - s) * hop_s >= BREAK_GAP:
            out.append(((s + e) / 2.0 - 0.5) * hop_s)
    local = median_filter(db, size=max(3, int(round(BREAK_CONTEXT / hop_s))) | 1, mode="nearest")
    dip = (db < local - BREAK_DIP_DB) & on
    for s, e in _runs(dip):
        if (e - s) * hop_s >= BREAK_DIP_MIN:
            out.append(((s + e) / 2.0 - 0.5) * hop_s)
    for (_, e0), (s1, _) in zip(lines[:-1], lines[1:]):
        out.append((e0 + s1) / 2.0)
    out.sort()
    merged: list[float] = []
    for b in out:
        if not merged or b - merged[-1] > 0.03:
            merged.append(float(b))
    return [b for b in merged if 0.0 < b < duration]

def _find_phrases(db: np.ndarray, on: np.ndarray, hop_s: float) -> list[tuple[float, float]]:
    """Pauses long or deep enough to be the end of one phrase and the start of the next."""
    from scipy.ndimage import median_filter

    out: list[tuple[float, float]] = []
    for s, e in _runs(~on):
        if s == 0 or e >= len(on):
            continue
        if (e - s) * hop_s >= PHRASE_GAP:
            out.append((s * hop_s, e * hop_s))
    local = median_filter(db, size=max(3, int(round(BREAK_CONTEXT / hop_s))) | 1, mode="nearest")
    dip = (db < local - PHRASE_DIP_DB) & on
    for s, e in _runs(dip):
        if (e - s) * hop_s >= PHRASE_DIP_MIN:
            out.append((s * hop_s, e * hop_s))
    return sorted(out)


def analyze_vocals(vocals: np.ndarray, sr: int, ta: TrackAnalysis) -> VocalMap:
    v = np.asarray(vocals, dtype=np.float32)
    mono = v.mean(axis=0) if v.ndim == 2 else v
    if mono.size < WIN or len(ta.beats) < 2:
        return _empty(ta, -120.0)

    hop_s = HOP / sr
    db = _smooth(_frame_db(mono))
    ref = float(np.percentile(db, REF_PERCENTILE))
    if ref < MIN_REF_DB:
        return _empty(ta, ref)

    on = _hysteresis(db, ref - ENTER_DB, ref - EXIT_DB)

    # merge short gaps (breaths), then drop short blips
    runs = _runs(on)
    gap_frames = int(round(MERGE_GAP / hop_s))
    merged: list[list[int]] = []
    for s, e in runs:
        if merged and s - merged[-1][1] <= gap_frames:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    min_frames = int(round(MIN_LINE / hop_s))
    merged = [m for m in merged if m[1] - m[0] >= min_frames]

    raw: list[tuple[float, float]] = []
    for s, e in merged:
        # frame i is centred on i * hop_s, so a run covers [s - 0.5, e - 0.5] frames
        raw.append((max(0.0, (s - 0.5) * hop_s), min(ta.duration, (e - 0.5) * hop_s)))

    beats = np.asarray(ta.beats, dtype=np.float64)
    lines = [
        VocalLine(start=float(s), end=float(e),
                  start_beat=_beat_index_at_or_before(beats, s),
                  end_beat=_beat_index_at_or_after(beats, e))
        for s, e in raw if e > s
    ]

    step = float(np.median(np.diff(beats)))
    beat_edges = np.concatenate([beats, [beats[-1] + step]])
    beat_act = _interval_activity(raw, beat_edges)
    bar_act = _interval_activity(raw, np.asarray(ta.downbeats, dtype=np.float64)) if ta.n_bars else []
    breaks = _find_breaks(db, on, raw, hop_s, ta.duration)
    phrases = _find_phrases(db, on, hop_s)
    return VocalMap(beat_activity=beat_act, bar_activity=bar_act, lines=lines, ref_db=ref, breaks=breaks,
                    phrases=phrases)


# --------------------------------------------------------------------------- queries

def vocal_free(vm: VocalMap, t0: float, t1: float, max_activity: float = 0.15) -> bool:
    """True if vocals cover at most max_activity of [t0, t1], or at most a 50 ms sliver."""
    if t1 < t0:
        t0, t1 = t1, t0
    span = t1 - t0
    covered = 0.0
    for ln in vm.lines:
        if ln.end <= t0:
            continue
        if ln.start >= t1:
            break
        covered += min(ln.end, t1) - max(ln.start, t0)
    if span <= 1e-6:
        return covered <= 0.0 and line_at(vm, t0) is None
    return covered <= max(0.05, max_activity * span)


def line_at(vm: VocalMap, t: float) -> VocalLine | None:
    starts = [ln.start for ln in vm.lines]
    i = bisect.bisect_right(starts, t) - 1
    if i >= 0 and vm.lines[i].start <= t <= vm.lines[i].end:
        return vm.lines[i]
    return None


def last_line_end_before(vm: VocalMap, t: float) -> float | None:
    best = None
    for ln in vm.lines:
        if ln.end <= t:
            best = ln.end
        else:
            break
    return best


def next_line_start_after(vm: VocalMap, t: float) -> float | None:
    for ln in vm.lines:
        if ln.start >= t:
            return ln.start
    return None


def break_near(vm: VocalMap, t: float, tol: float) -> float | None:
    """The break closest to t within tol seconds, else None."""
    i = bisect.bisect_left(vm.breaks, t)
    best = None
    for j in (i - 1, i):
        if 0 <= j < len(vm.breaks) and abs(vm.breaks[j] - t) <= tol:
            if best is None or abs(vm.breaks[j] - t) < abs(best - t):
                best = vm.breaks[j]
    return best


def cut_ok(vm: VocalMap, t: float, tol: float = 0.12) -> bool:
    """True if t is outside every line, or a break lies within tol of t."""
    return line_at(vm, t) is None or break_near(vm, t, tol) is not None

# --------------------------------------------------------------------------- cached entry

def get_vocal_map(track_path, ta: TrackAnalysis) -> VocalMap:
    import soundfile as sf

    from . import stems

    cache = stems.stems_dir() / f"{ta.fingerprint}_vocalmap.json"
    if cache.exists():
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
            if d.get("version") == VOCALMAP_VERSION:
                return VocalMap.from_dict(d)
        except (ValueError, KeyError, TypeError):
            pass
    # New songs have no vocal stem yet: separate it now (cached for next time).
    from . import audio
    v = stems.separate_vocals(track_path)
    vm = analyze_vocals(v, audio.SR, ta)
    tmp = Path(str(cache) + ".tmp")
    tmp.write_text(json.dumps(vm.to_dict()), encoding="utf-8")
    tmp.replace(cache)
    return vm


def phrase_end_in(vm: VocalMap, t0: float, t1: float) -> float | None:
    """Latest phrase end (a real pause starts) within [t0, t1], or a line end there."""
    ends = [a for a, _ in vm.phrases if t0 <= a <= t1] + [ln.end for ln in vm.lines if t0 <= ln.end <= t1]
    return max(ends) if ends else None


def phrase_start_in(vm: VocalMap, t0: float, t1: float) -> float | None:
    """Earliest phrase start (voice resumes after a real pause) within [t0, t1], or a line start there."""
    starts = [b for _, b in vm.phrases if t0 <= b <= t1] + [ln.start for ln in vm.lines if t0 <= ln.start <= t1]
    return min(starts) if starts else None
