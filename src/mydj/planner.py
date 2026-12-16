"""Transition planning: decide where, how long and with which technique to mix A into B.

This is the rule-based "DJ brain". Every rule is one a working DJ would recognise:
mix on phrase boundaries, overlap sparse parts not full ones, never stack two
basslines, land the incoming drop where the outgoing track ends, and when tempos are
too far apart do not force a beatmatch: echo out instead.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np

from .analysis import TrackAnalysis
from .keys import camelot_distance

MAX_STRETCH = 0.08  # beyond 8% tempo change, time-stretching starts to sound processed


@dataclass
class TransitionPlan:
    technique: str            # "blend", "drop_swap" or "echo_out"
    a_start_bar: int          # bar of A where the transition starts
    b_start_bar: int          # bar of B that is aligned with it
    length_bars: int          # overlap length in A's bars (0 for echo_out)
    tempo_ratio: int | float  # beats of A per beat of B on the shared grid (1, 2 or 0.5)
    stretch_pct: float        # how far B is stretched during the overlap
    key_distance: int
    score: float
    reasons: list[str]
    # Vocal-aware fields (stems). Times are in each track's own seconds.
    entry_label: str = "intro"        # where B comes in: "intro", "verse" or "hook"
    acapella: bool = False            # A's instrumental drops out, A's vocal rides over B's beat
    a_vox_end: float | None = None    # end of A's last vocal line before the swap
    b_vox_on: float | None = None     # where B's vocals switch on (a line start, pickups included)
    a_vox_fade: float = 0.3           # seconds; short when A is cut at a breath inside a long line
    flavor: str = ""                  # for echo_out: "echo", "slam" or "filter"
    extra: dict = field(default_factory=dict)   # move-specific numbers (loop unit, held rate, ...)

    def to_dict(self) -> dict:
        return asdict(self)


EVEN_RATIOS = (1.0, 2.0, 0.5)
# 3:2 and 2:3: three beats of one song in two of the other (125 against 84 BPM). Bars do not
# line up one to one, so these only suit moves where the two beats never play together.
TRIPLET_RATIOS = (1.5, 2.0 / 3.0)


def tempo_relation(a: TrackAnalysis, b: TrackAnalysis, ratios=EVEN_RATIOS) -> tuple[float, float]:
    """Return (ratio, stretch) where ratio maps B beats onto A beats (beats of A per beat of B).

    ratio 2 means one B beat spans two A beats (B is half tempo, e.g. 87 into 174); 1.5 means
    three A beats to two B beats. stretch is the fractional tempo change B needs on that mapping.
    """
    best = (1.0, 9.9)
    for ratio in ratios:
        eff = b.bpm * ratio
        stretch = abs(a.bpm / eff - 1.0)
        if stretch < best[1]:
            best = (ratio, stretch)
    return best


def _section_starts(t: TrackAnalysis) -> list[int]:
    return [s.start_bar for s in t.sections]


def _density(t: TrackAnalysis, a: int, b: int) -> float:
    h = t.bar_harmonic_db[a:b]
    return float(np.mean(h)) if len(h) else -40.0


def _energy(t: TrackAnalysis, a: int, b: int) -> float:
    e = t.bar_energy_db[a:b]
    return float(np.mean(e)) if len(e) else -40.0


def _first_full_start(t: TrackAnalysis) -> int | None:
    """Bar where the track first gets going (first tonally full, loud section)."""
    for s in t.sections:
        if s.density == "full" and s.level != "low" and s.start_bar > 0:
            return s.start_bar
    return None


def plan_transition(a: TrackAnalysis, b: TrackAnalysis) -> TransitionPlan:
    ratio, stretch = tempo_relation(a, b)
    kd = camelot_distance(a.camelot, b.camelot)
    reasons: list[str] = []

    if stretch > MAX_STRETCH or a.n_bars < 24 or b.n_bars < 8:
        return _plan_echo_out(a, b, ratio, stretch, kd)

    a_bounds = set(_section_starts(a)) | {a.n_bars}  # the track's own end is a phrase line too
    b_drop = _first_full_start(b)
    candidates: list[TransitionPlan] = []
    lengths = (32, 16, 8, 4)
    # Mix out somewhere in the last 45% of A, always on a 4-bar line.
    lo = int(a.n_bars * 0.55)
    for L in lengths:
        for s in range(lo - lo % 4, a.n_bars - L + 1, 4):
            sc, why = 0.0, []
            on_section = s in a_bounds
            if on_section:
                sc += 3.0
                why.append(f"starts on A's section line at bar {s}")
            elif s % 8 == 0:
                sc += 1.0
            # The swap point (end of the overlap) on A's phrase line matters as much as the start.
            if s + L in a_bounds:
                sc += 3.0
                why.append(f"swap lands on A's section line at bar {s + L}")
            # Dead air: both tracks quiet at once (A fading out over B's soft intro).
            ae = np.asarray(a.bar_energy_db[s:s + L])
            bi = np.minimum((np.arange(L) / ratio).astype(int), len(b.bar_energy_db) - 1)
            be = np.asarray(b.bar_energy_db)[bi]
            combined = 10 * np.log10(10 ** (ae / 10) + 10 ** (be / 10))
            sc -= 0.6 * float(np.sum(np.maximum(0.0, -8.0 - combined)))
            # Overlapping full against full (two melodies or vocals) is the main thing to avoid.
            a_dens = _density(a, s, s + L)
            b_dens = _density(b, 0, L)
            clash = max(0.0, (a_dens + 12) / 12) * max(0.0, (b_dens + 12) / 12)
            # Two full parts on top of each other (vocals over vocals) gets worse the longer it lasts.
            sc -= 6.0 * clash * (L / 8)
            if a_dens < -12:
                why.append("A is sparse during the overlap (outro)")
            if b_dens < -12:
                why.append("B's intro is sparse")
            # The best blends end exactly where B's first full section arrives.
            if b_drop is not None and b_drop == L:
                sc += 4.0
                why.append(f"B's first full section lands as A leaves (bar {L} of B)")
            elif b_drop is not None and b_drop < L:
                sc -= 2.0  # B's full part would start while A is still playing
            # Do not throw away much of A: prefer leaving near its natural end.
            leftover = a.n_bars - (s + L)
            sc -= 0.15 * leftover
            # Long blends need harmonic compatibility.
            if kd >= 3:
                sc -= 0.25 * L
            elif kd <= 1:
                sc += 0.05 * L
            sc -= 20 * stretch
            technique = "blend" if L >= 16 else "drop_swap"
            candidates.append(TransitionPlan(technique, s, 0, L, ratio, round(stretch * 100, 2), kd, round(sc, 2), why))

    if not candidates:
        return _plan_echo_out(a, b, ratio, stretch, kd)
    best = max(candidates, key=lambda p: p.score)
    reasons.extend(best.reasons)
    reasons.append(f"tempo {a.bpm:.1f} -> {b.bpm:.1f} BPM, B stretched {best.stretch_pct:.1f}%"
                   + (" (half/double time)" if ratio != 1.0 else ""))
    reasons.append(f"keys {a.camelot_str} -> {b.camelot_str}, Camelot distance {kd}"
                   + (" (clash: kept short)" if kd >= 3 else ""))
    best.reasons = reasons
    return best


def _plan_echo_out(a: TrackAnalysis, b: TrackAnalysis, ratio: float, stretch: float, kd: int) -> TransitionPlan:
    # Leave A on its last section line that is at least 8 bars from the end, or 8 bars from the end.
    end = max(4, a.n_bars - 8)
    starts = [s for s in _section_starts(a) if a.n_bars * 0.6 <= s <= end]
    s = starts[-1] if starts else end - end % 4
    why = [
        f"tempos too far apart to beatmatch ({a.bpm:.1f} vs {b.bpm:.1f} BPM, {stretch * 100:.1f}% stretch needed)"
        if stretch > MAX_STRETCH else "track too short for a long blend",
        f"A echoes out at bar {s}, B starts clean on the next downbeat",
    ]
    return TransitionPlan("echo_out", s, 0, 0, ratio, 0.0, kd, 0.0, why)


# --------------------------------------------------------------------------- set ordering

def pair_cost(a: TrackAnalysis, b: TrackAnalysis) -> float:
    _, stretch = tempo_relation(a, b)
    kd = camelot_distance(a.camelot, b.camelot)
    tempo_cost = stretch * 100 if stretch <= MAX_STRETCH else 20 + stretch * 100
    # Circle of fifths: 0-1 steps mix cleanly, 2 is workable, 3+ clashes. A clash used to
    # cost about as much as a 6% stretch, so tempo always won; now it costs far more.
    return tempo_cost + 2.0 * max(0, kd - 1) + 6.0 * max(0, kd - 2)


def order_set(tracks: list[TrackAnalysis], start: int | None = None) -> list[int]:
    """Order a playlist: greedy nearest neighbour from the calmest track, then 2-opt."""
    n = len(tracks)
    if n <= 2:
        return list(range(n))
    cost = np.array([[pair_cost(a, b) if a is not b else 0.0 for b in tracks] for a in tracks])
    if start is None:
        start = int(np.argmin([np.mean(t.bar_energy_db) + t.bpm / 100 for t in tracks]))
    order = [start]
    left = set(range(n)) - {start}
    while left:
        nxt = min(left, key=lambda j: cost[order[-1], j])
        order.append(nxt)
        left.remove(nxt)

    def total(o):
        return sum(cost[o[i], o[i + 1]] for i in range(len(o) - 1))

    improved = True
    while improved:
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                if total(cand) < total(order) - 1e-9:
                    order, improved = cand, True
    return order
