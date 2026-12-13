"""Smoothing pass: the filter and fader work a DJ adds around each move.

Runs on a finished plan, after the moves are placed, and only ever touches a band or fader
where that move left it alone, so it cannot bend a blend, a vocal handover or a drop.

  - Opening filter: when B comes in on its own (after an echo, a fade, a lyric loop...), it
    often opens with a low cut (thin, no bass) or a high cut (muffled) that sweeps open over
    a bar or a few. Alternates between the two, and uses the other one when the move already
    holds that band; hype keeps more drops hard and full.
  - Exit filter: before a hard stop or a fade, A's top end is rolled down so it leaves softer.
  - Blends and mashups already ride every band, so their fader curves (equal power, over half
    the blend each way) are drawn where the move is placed, in livemix.attach.
  - The set fades up from a muffled intro and fades out at the very end.

The tempo side of this (holding both songs at one shared tempo through a transition and
drifting slowly back to each song's own tempo while it plays alone) lives in livemix.tempo_map.
"""
from __future__ import annotations

import numpy as np

# Moves where B comes in on its own, and whether its filter opens at the start of the
# transition (B fades or lands under A there) or at its end (B's drop).
SOLO_ENTRY = {"echo_out": "end", "spinback": "end", "brake": "end", "scratch_in": "end", "echo_cut": "end",
              "cut": "end", "bend": "end", "fade": "start"}   # lyric_loop: B slams in full on its drop
# Moves where A stops hard, or fades out, at the end of the transition window.
HARD_EXIT = ("echo_out", "spinback", "brake", "scratch_in", "fade", "cut", "echo_cut")
# How many bars an opening filter takes to sweep open, and how often one is used, by mood.
OPEN_BARS = {"chill": 4, "normal": 2, "hype": 1}
OPEN_EVERY = {"chill": 1, "normal": 1, "hype": 3}


def _value(points: list[tuple[float, float]], t: float) -> float:
    if not points:
        return 1.0
    return float(np.interp(t, [p[0] for p in points], [p[1] for p in points]))


def _free(deck, name: str, t0: float, t1: float, need_end: bool = True) -> bool:
    """True when the band has no breakpoints in [t0, t1] and sits at full there."""
    pts = deck.env[name]
    if any(t0 - 0.02 <= t <= t1 + 0.02 for t, _ in pts):
        return False
    if abs(_value(pts, t0) - 1.0) > 1e-3:
        return False
    return not need_end or abs(_value(pts, t1) - 1.0) < 1e-3


def _bar(deck) -> float:
    return 240.0 / max(60.0, float(deck.ta.bpm))


def _open(deck, t: float, kind: str, bars: int) -> bool:
    """B opens with a low cut or a high cut on its drop at t, sweeping open over `bars` bars."""
    L = bars * _bar(deck)
    if kind == "low":
        if not _free(deck, "low", t - 0.05, t + L):
            return False
        deck.add_env("low", [(t - 0.02, 1.0), (t, 0.08), (t + 0.6 * L, 0.55), (t + L, 1.0)])
        if _free(deck, "mid", t - 0.05, t + 0.5 * L):
            deck.add_env("mid", [(t - 0.02, 1.0), (t, 0.75), (t + 0.5 * L, 1.0)])
    else:
        if not _free(deck, "high", t - 0.05, t + L):
            return False
        deck.add_env("high", [(t - 0.02, 1.0), (t, 0.12), (t + 0.6 * L, 0.6), (t + L, 1.0)])
        if _free(deck, "mid", t - 0.05, t + 0.6 * L):
            deck.add_env("mid", [(t - 0.02, 1.0), (t, 0.6), (t + 0.6 * L, 1.0)])
    return True


def _close(deck, t: float, bars: int) -> bool:
    """A's top end rolls down over the last `bars` bars before a hard stop at t."""
    L = bars * _bar(deck)
    t0 = t - L
    if t0 <= deck.g_start + 1.0 or not _free(deck, "high", t0, t - 0.03, need_end=False):
        return False
    deck.add_env("high", [(t0, 1.0), (t - 0.03, 0.45)])
    return True


# Moves where B's drop lands on A's exit with nothing else carrying the downbeat before it.
CREEP = ("lyric_loop", "roll_drop", "loop_roll", "vocal_over_loop", "bend", "scratch_in", "cut", "echo_cut",
         "drop_swap", "gate_chop", "scratch_out", "vocal_throw")
CREEP_S = 0.12


def _creep_in(B, pre_now: float = 0.03) -> bool:
    """Start B a little earlier, fading up into its drop. Many songs pause for a breath right
    before their own drop; in a mix that breath turns into dead air unless B's pickup fills it."""
    g0 = B.g_start
    if any(abs(t - g0) < 0.5 for t, _ in B.env["gain"]):
        return False                      # the move already shapes B's entry
    drop_g = g0 + pre_now
    B.in_start = max(0.0, B.in_start - (CREEP_S - pre_now))
    start_g = B.g_start
    if drop_g - start_g < 0.02:
        return False
    B.add_env("gain", [(start_g, 0.0), (drop_g - 0.01, 0.75), (drop_g, 1.0)])
    return True


def smooth(mix, mood: str = "normal"):
    """Add opening and closing filters and the set's fade in and out. Returns the same mix.
    With mood "auto", each transition uses the mood the engine picked for it."""
    decks, kinds = mix.decks, ("low", "high")
    opened = 0
    for k, tr in enumerate(mix.transitions):
        p, A, B = tr.plan, decks[tr.a], decks[tr.b]
        tech = p.technique
        m = p.extra.get("mood", mood)
        m = m if m in OPEN_BARS else "normal"
        bars = OPEN_BARS[m]
        if tech == "fade":
            # A rolls off across the whole fade; a hard stop gets the mood's last bars.
            closed = _close(A, tr.t_end, max(1, p.length_bars))
        else:
            closed = tech in HARD_EXIT and _close(A, tr.t_start, 1 if m == "hype" else 2)
        if closed:
            p.reasons.append("A's highs roll off over the last bars so it leaves softly")
        if tech in CREEP:
            _creep_in(B)
        # B's first big hit (a "bang") lands on the transition's downbeat at full level: never
        # under a filter that is still opening.
        if tech in SOLO_ENTRY and k % OPEN_EVERY[m] == 0 and not p.extra.get("bang"):
            t_open = tr.t_start if SOLO_ENTRY[tech] == "start" else tr.t_end
            first = kinds[opened % 2]
            for kind in (first, kinds[1 - kinds.index(first)]):
                if _open(B, t_open, kind, bars):
                    opened += 1
                    what = "a low cut, bass held back" if kind == "low" else "a high cut, muffled"
                    p.reasons.append(f"B opens with {what}, and the filter sweeps open over {bars} bar{'s' * (bars > 1)}")
                    break

    if decks:
        first, last = decks[0], decks[-1]
        # The night starts muffled and opens up over 4 bars.
        _open(first, first.g_start + 0.03, "high", 4)
        # And the last song fades out over its final 16 seconds.
        t1 = last.g_end
        if _free(last, "gain", t1 - 16.0, t1, need_end=False) and t1 - 16.0 > last.g_start + 8.0:
            last.add_env("gain", [(t1 - 16.0, 1.0), (t1 - 6.0, 0.55), (t1, 0.0)])
    return mix
