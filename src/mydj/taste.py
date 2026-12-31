"""What the blind votes taught about a handover (2026-12-27, old planner against new: 4 to 4).

Both planners lost on the same faults, so these are costs on the finished candidates:
- a loop that runs on: 8 bars at 98 BPM (20 s) got boring, 4 to 8 bars in up to 15 s won
- two beats at once whose hits do not line up, even at one tempo ("snares and hats so messed up")
- a landing on nothing special: no chorus, no drop, no first big hit, no lift
- a filter fade between songs that do not fit in key: smooth, but only a fade
"""

from __future__ import annotations

import numpy as np

LOOP_MAX_S = 16.0        # longest A's beat may loop under B's voice
LOOP_COST = 6.0
ROLL_MAX_S = 10.0        # longest a loop roll (always four bars) may take
GROOVE_OK = 0.5          # drum agreement from here up is clean (voted clean 0.56 and up, messy 0.39 and down)
GROOVE_COST = 4.0        # at no agreement at all; earlier votes agree only weakly, so it is no ban
FLAT_COST = 3.0
FADE_COST = 2.0
STEPS = 16
BANDS = ((40, 120), (1200, 6000), (7000, 14000))   # kick, snare, hats
_STEPS: dict[str, np.ndarray | None] = {}


def drum_steps(ta) -> np.ndarray | None:
    """How hard kick, snare and hats hit on each 16th of each bar (bars x 3 x 16), from the drum
    stem. Cached next to the stems; None when there is no stem."""
    fp = ta.fingerprint
    if fp in _STEPS:
        return _STEPS[fp]
    from .stems import drums_path, stems_dir

    out, n = None, max(0, len(ta.downbeats) - 1)
    try:
        f = stems_dir() / f"{fp}_drumsteps.npy"
        if f.exists():
            out = np.load(f)
        if out is None or out.shape != (n, len(BANDS), STEPS):
            import soundfile as sf
            from scipy.signal import butter, sosfilt

            x, sr = sf.read(str(drums_path(ta.path)), dtype="float32", always_2d=True)
            x, d = x.mean(1), np.asarray(ta.downbeats, float)
            grid = d[:-1, None] + np.diff(d)[:, None] * np.arange(STEPS + 1) / STEPS
            at = np.clip(((grid - 0.012) * sr).astype(int), 0, len(x))
            rows = []
            for lo, hi in BANDS:
                e = np.cumsum(np.r_[0.0, sosfilt(butter(4, [lo, min(hi, sr * 0.45)], "band", fs=sr, output="sos"), x) ** 2])
                v = np.sqrt(np.diff(e[at], axis=1).clip(0) / np.maximum(1, np.diff(at, axis=1)))
                rows.append(np.maximum(0.0, v - 0.6 * np.roll(v, 1, axis=1)))     # new hits, not ringing
            out = np.stack(rows, 1).astype(np.float32)
            np.save(f, out)
    except Exception:  # noqa: BLE001 - no stem or unreadable: nothing is said about the drums
        out = None
    _STEPS[fp] = out
    return out


def _profile(steps: np.ndarray, bar: int, bars: int, double: bool) -> np.ndarray | None:
    """The average bar; with double, two of its bars folded onto one bar of a half time partner."""
    x = steps[max(0, bar):bar + bars * (2 if double else 1)]
    if double:
        x = x[:len(x) // 2 * 2]
        x = np.concatenate([x[0::2], x[1::2]], axis=2)
        x = np.maximum(x[..., 0::2], x[..., 1::2])
    return x.mean(0) if len(x) else None


def groove(ta, tb, a_bar: int, b_bar: int, bars: int) -> float | None:
    """How well the two drum patterns line up where they play together: 1 the same, 0 unrelated."""
    A, B = drum_steps(ta), drum_steps(tb)
    if A is None or B is None or not len(A) or not len(B):
        return None
    ratio = float(np.median(np.diff(ta.downbeats)) / np.median(np.diff(tb.downbeats)))
    pa, pb = _profile(A, a_bar, bars, ratio < 0.7), _profile(B, b_bar, bars, ratio > 1.4)
    if pa is None or pb is None:
        return None
    pa, pb = (p - p.mean(1, keepdims=True) for p in (pa, pb))
    size = np.linalg.norm(pa, axis=1) * np.linalg.norm(pb, axis=1)
    if (size < 1e-9).any():
        return None                       # one side has no beat there: nothing to clash with
    return float(np.mean((pa * pb).sum(1) / size))


def adjust(cands, ta, tb, label_at, hit_at, fit) -> None:
    """Take the votes' costs off each candidate's score."""
    from .livemix import BLENDS, SOFT_EXITS, exit_landing_bar

    bar_s = 240.0 / ta.bpm
    for p in cands:
        _, d = exit_landing_bar(p)
        if p.technique in ("vocal_over_loop", "lyric_loop") and p.length_bars * bar_s > LOOP_MAX_S:
            p.score -= LOOP_COST
            p.reasons.append(f"(a {p.length_bars * bar_s:.0f} s loop gets boring)")
        if p.technique == "loop_roll" and 4 * bar_s > ROLL_MAX_S:
            p.score -= LOOP_COST
            p.reasons.append(f"(a {4 * bar_s:.0f} s roll gets boring)")
        if p.technique in BLENDS:
            g = groove(ta, tb, int(p.a_start_bar), int(p.b_start_bar), max(1, int(p.length_bars)))
            if g is not None and g < GROOVE_OK:
                p.score -= GROOVE_COST * min(1.0, (GROOVE_OK - g) / GROOVE_OK)
                p.reasons.append(f"(the two drum patterns do not line up: {g:.2f})")
        if p.entry_label != "hook" and label_at(d) not in ("chorus", "drop") and not hit_at(d):
            p.score -= FLAT_COST
            p.reasons.append("(B lands on nothing special)")
        if fit.key_rel == "clash" and p.technique in ("filter_swap", *SOFT_EXITS):
            p.score -= FADE_COST if p.technique == "filter_swap" else FADE_COST / 2
