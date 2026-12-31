"""How well two songs fit together: tempo, key and genre, the way a DJ judges a pair.

Tempo. The real relation counts half and double time: 70 BPM rap and 140 BPM trap share a beat.
The gap is the smallest stretch that brings B's beat onto A's (or half or double of it). Studies
of real DJ mixes (Kim et al., ISMIR 2020) find tempo moved by less than 5% in 86% of
transitions; MyDJ itself holds a song at most 4% off its own tempo (livemix.MAX_HOLD).

Key (harmonic mixing, Camelot wheel; Mixed In Key, DJ.Studio, Native Instruments guides):
  same       the same key: anything works
  relative   the same number, other letter (A minor and C major)
  adjacent   one step round the wheel (a fifth up or down)
  boost      two steps up, same letter: the "energy boost"; fine for a short overlap
  diagonal   one step and the other letter: workable, a little colour
  clash      everything else: two melodies over each other sound wrong
A key found with low confidence counts as unknown, which is treated like "diagonal".

The grade decides what a transition may do:
  perfect  tempos within 3% and keys same, relative or adjacent: long blends, back and forth,
           mashups, lyric loops over B's beat, a cappella over B's lead-in
  good     tempos within 6% and keys not clashing: blends, filter swaps, drums in, loops
  poor     everything else: no layered melodies, no loops over clashing material; the move is a
           clean handover (ease, a cappella drop, roll into the drop, a short fade)
"""

from __future__ import annotations

import math
from dataclasses import dataclass

KEY_CONF_MIN = 0.03        # best-vs-runner-up key score gap; below this the key is a guess
TEMPO_PERFECT = 0.04
TEMPO_GOOD = 0.08

# Moves that layer A's and B's music (melody, chords or voice over the other's harmony).
HARMONIC = ("blend", "mashup", "trade", "vocal_over_loop", "bass_swap", "filter_swap", "double_drop")
# Moves that need the beats to agree (B's beat under A's, or a loop retimed to B's bar).
BEATS = ("blend", "mashup", "trade", "drums_in", "filter_swap", "bass_swap", "loop_roll", "vocal_over_loop",
         "drum_bridge", "ride", "double_drop", "juggle")
# Showpieces: only for pairs that really fit.
# Loops that play in A's own time, with B only dropping after them (nothing of the two songs
# plays on top of each other): a pair a little apart in tempo can still take them.
IN_A_TIME: tuple[str, ...] = ()   # v14 tried lyric_loop and loop_roll here: a 310 ms flam on a 9% pair
NEAR_TEMPO = 0.15
FANCY = ("trade", "mashup", "bass_swap", "vocal_over_loop", "lyric_loop", "loop_roll", "drums_in", "double_drop", "juggle")
# Real DJs' most common move on pairs whose keys clash (tools/mixlearn, 129 mixes: 37 to 48% of
# them): a short EQ'd blend, about 12 s, where the basslines trade places so the two never stack.
# MyDJ allows it on a pair whose tempos lock and whose only problem is the key, at 4 bars at most.
SHORT_EQ = ("blend", "filter_swap")
SHORT_EQ_BARS = 4
# Clean handovers that work for any pair.
SAFE = ("ease", "filter_out", "acapella_drop", "roll_drop", "fade", "bend", "cut", "echo_cut",
        "drop_swap", "vocal_throw", "reverse_in", "stutter_in", "gate_chop", "scratch_out", "freeze_wash")


@dataclass
class Match:
    grade: str              # "perfect", "good" or "poor"
    tempo_gap: float        # smallest stretch between the beats (0.02 = 2%)
    tempo_k: float          # 1.0 direct, 0.5 or 2.0 for half or double time
    key_rel: str            # same, relative, adjacent, boost, diagonal, unknown, clash
    key_steps: int          # Camelot distance
    genre_gap: int          # 0 same genre, 1 related, 2 far apart, -1 unknown

    def text(self) -> str:
        t = f"{100 * self.tempo_gap:.1f}% tempo gap" + (" (half/double time)" if self.tempo_k != 1.0 else "")
        return f"{self.grade} match: {t}, keys {self.key_rel}"


def tempo_gap(bpm_a: float, bpm_b: float) -> tuple[float, float]:
    best = (9.9, 1.0)
    for k in (1.0, 0.5, 2.0):
        g = abs(math.log(bpm_b * k / max(1e-6, bpm_a)))
        if g < best[0] - 1e-9:
            best = (g, k)
    return math.exp(best[0]) - 1.0, best[1]


def key_relation(ta, tb) -> tuple[str, int]:
    from .keys import camelot_distance

    ca, cb = ta.camelot, tb.camelot
    steps = camelot_distance(ca, cb)
    if min(getattr(ta, "key_confidence", 1.0), getattr(tb, "key_confidence", 1.0)) < KEY_CONF_MIN:
        return "unknown", steps
    (na, la), (nb, lb) = ca, cb
    up = (nb - na) % 12
    if na == nb and la == lb:
        return "same", steps
    if na == nb:
        return "relative", steps
    if la == lb and up in (1, 11):
        return "adjacent", steps
    if la == lb and up == 2:
        return "boost", steps
    if la != lb and up in (1, 11):
        return "diagonal", steps
    return "clash", steps


def key_shift_hint(outgoing, incoming) -> tuple[int, str] | None:
    """Suggest a one-semitone shift for an otherwise incompatible pair."""
    from .keys import camelot, camelot_distance, key_name

    relation, _ = key_relation(outgoing, incoming)
    if relation not in ("clash", "diagonal"):
        return None
    candidates = []
    for semitones in (-1, 1):
        pitch = (incoming.key_pc + semitones) % 12
        distance = camelot_distance(outgoing.camelot, camelot(pitch, incoming.key_mode))
        if distance <= 1:
            candidates.append((distance, semitones, key_name(pitch, incoming.key_mode)))
    if not candidates:
        return None
    _, semitones, key = min(candidates)
    return semitones, key


def match(ta, tb, genre_a: str = "", genre_b: str = "") -> Match:
    gap, k = tempo_gap(ta.bpm, tb.bpm)
    rel, steps = key_relation(ta, tb)
    from .genre import genre_gap
    gg = genre_gap(genre_a, genre_b)
    if gap <= TEMPO_PERFECT and rel in ("same", "relative", "adjacent"):
        grade = "perfect"
    elif gap <= TEMPO_GOOD and rel != "clash":
        grade = "good"
    else:
        grade = "poor"
    if gg == 2 and grade == "perfect":
        grade = "good"          # two worlds apart: fits on paper, a showpiece still sounds odd
    return Match(grade, round(gap, 4), k, rel, steps, gg)


def adjust(cands, m: Match, mood_name: str) -> None:
    """Score each candidate move by how well the pair fits (in place, with a reason)."""
    for p in cands:
        t = p.technique
        d = 0.0
        if m.grade == "perfect":
            if t in FANCY:
                d += 1.5
            if t == "fade":
                d -= 2.0
            if t == "ease":
                d -= 2.5          # the songs fit: let them overlap instead (Ozan: "ease aint the best")
        elif m.grade == "good":
            if t == "ease":
                d -= 1.5
            if t == "trade":
                d -= 6.0          # back and forth only when everything matches
            if t in ("mashup", "bass_swap"):
                d -= 1.5
        else:
            key_only = m.tempo_gap <= TEMPO_PERFECT and m.tempo_k == 1.0
            if key_only and t in SHORT_EQ and getattr(p, "length_bars", 99) <= SHORT_EQ_BARS:
                # A short EQ swap, the way DJs get past a key clash. His votes: long mixes 7 of 10
                # liked on clashing keys, soft exits 10 of 33, so with the taste model it costs nothing.
                from .tastemodel import on
                d -= 0.0 if on() else 1.0
                p.score += d
                p.reasons.append(f"{m.text()}: a short {SHORT_EQ_BARS}-bar EQ swap, so the keys barely meet ({d:+.1f})")
                continue
            if getattr(p, "extra", {}).get("ride"):
                d -= 0.5          # a tempo ride lines the beats up first (djmoves): small cost only
            elif t in IN_A_TIME and m.tempo_gap <= NEAR_TEMPO:
                d -= 1.5          # the loop runs in A's own time and B only drops after it: a
                                  # tempo a little off does not clash (v14: more showpieces)
            elif t in FANCY or t in HARMONIC:
                d -= 6.0          # no layering, no loops over a pair that does not fit
            if t in ("ease", "filter_out"):
                d += 1.5 if t == "ease" else 1.0     # ease is for songs that do not match (Ozan, 2026-12-13)
            if t in ("acapella_drop", "roll_drop") and m.tempo_k != 1.0 and m.tempo_gap > 0.15:
                d -= 1.0
        if m.key_rel == "clash" and t in HARMONIC + ("lyric_loop", "drums_in"):
            d -= 3.0
        if m.key_rel == "boost" and t in ("blend", "filter_swap", "drums_in"):
            d += 0.5             # a lift: the room feels the step up
        if d:
            p.score += d
            p.reasons.append(f"{m.text()} ({d:+.1f})")
