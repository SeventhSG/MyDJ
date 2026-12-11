"""Remix moments: what a DJ does to a song while it plays on its own, between transitions.

A DJ does not only mix from one song into the next. While a track runs they play with it,
mostly right before the song's own big moments (its hook or a section that gets louder), so
the moment hits harder:

  drop_out      the beat drops out under the voice for the last beats before the hook, and
                slams back on the one (the crowd hears the singer alone for a moment)
  drum_break    everything but the drums and the voice falls away for a bar, then the full
                song comes back on the hook
  roll_in       the beat before the hook repeats in halves and quarters under a rising
                high-pass (a beat roll), the voice carrying on; the hook lands on the one
  filter_build  the low end is filtered out over the bars before the hook (a build), and
                snaps back on the one

Rules: never within eight bars of a transition, never twice in sixteen bars, never on a band
or fader a transition already moves, and only on bars that have what the trick needs (a voice
for a drop-out, a split drum stem for a drum break, a machine-tight grid for a roll). Every
moment ends exactly on the target bar's downbeat, at full level: heavy, but in time.
"""
from __future__ import annotations

import numpy as np

# Moments per song, and which tricks, by mood (chill only filters).
PER_SONG = {"chill": 1, "normal": 2, "hype": 3}
KINDS = {"chill": ("filter_build",),
         "normal": ("drop_out", "filter_build", "drum_break", "roll_in"),
         "hype": ("roll_in", "drop_out", "drum_break", "filter_build")}
MARGIN_BARS = 8          # keep clear of the transitions on both sides
GAP_BARS = 16            # between two moments in one song
EPS = 0.004
LABEL = {"drop_out": "beat drops out", "drum_break": "drum break", "roll_in": "beat roll",
         "filter_build": "filter build"}


def _flat_one(pts: list[tuple[float, float]], t0: float, t1: float) -> bool:
    """True when this fader sits at full from t0 to t1 and nothing else moves it nearby, so
    points added there cannot bend a ramp that belongs to a transition."""
    if any(t0 - 2.0 <= t <= t1 + 2.0 for t, _ in pts):
        return False
    left = [v for t, v in pts if t < t0]
    right = [v for t, v in pts if t > t1]
    return (not left or abs(left[-1] - 1.0) < 1e-3) and (not right or abs(right[0] - 1.0) < 1e-3)


def _targets(c, lo_bar: int, hi_bar: int) -> list[int]:
    """The song's own big moments in [lo_bar, hi_bar]: hook starts first, then sections that
    come in louder than the one before."""
    ta = c.ta
    # The song's structure first: where a chorus or a drop starts (after its build, best of all).
    # A DJ plays with the run-up to the payoff, never with the middle of a verse or the outro.
    try:
        from .structure import analyse
        st = analyse(c)
        heads = [b for b in range(max(2, lo_bar), hi_bar + 1)
                 if st.starts_section(b) and st.label(b) in ("chorus", "drop") and not st.fading[b]]
        heads.sort(key=lambda b: (st.label(b - 1) != "pre", b))
        if heads:
            return heads
    except Exception:  # noqa: BLE001 - fall back to hooks and rises
        pass
    hooks = sorted({h0 for h in (c.hooks or []) for h0 in (h.start_bar, *h.repeats)})
    rises = []
    secs = list(getattr(ta, "sections", []) or [])
    for prev, sg in zip(secs, secs[1:]):
        if getattr(sg, "level", 0) > getattr(prev, "level", 0):
            rises.append(sg.start_bar)
    out = []
    for b in hooks + rises:
        if lo_bar <= b <= hi_bar and b not in out:
            out.append(b)
    return out


def _regular(ta, b0: int, b1: int, tol: float = 0.008) -> bool:
    db = np.asarray(ta.downbeats, float)
    if b0 < 1 or b1 >= len(db):
        return False
    bars = np.diff(db[b0 - 1:b1 + 1])
    return bool(len(bars) and np.max(np.abs(bars / np.median(bars) - 1)) <= tol)


def _apply(kind: str, d, c, h: int, mood: str) -> bool:
    from .levels import inst_bars, quiet
    from .render import Loop
    from .stems import has_drums

    ta, vm = c.ta, c.vm
    if h < 2 or h + 1 >= len(ta.downbeats):
        return False
    t_h = float(d.to_global(ta.downbeats[h]))
    bar = t_h - float(d.to_global(ta.downbeats[h - 1]))
    beat = bar / 4
    lb = inst_bars(ta)
    if quiet(lb, [h - 1], -10.0) or quiet(lb, [h], -8.0):
        return False             # no beat to play with, or nothing to land on
    act = float(vm.bar_activity[h - 1]) if vm is not None and h - 1 < len(vm.bar_activity) else 0.0

    if kind == "drop_out":
        n = 4 if mood == "hype" else 2                      # beats without the beat
        t0 = t_h - n * beat
        if act < 0.6 or not _flat_one(d.env["inst"], t0, t_h):
            return False
        # Someone must be singing through those beats, or the room hears nothing (v13: -50 dB).
        s0, s1 = float(d.to_track(t0)), float(ta.downbeats[h])
        sung = sum(max(0.0, min(ln.end, s1) - max(ln.start, s0)) for ln in vm.lines)
        if sung < 0.8 * (s1 - s0):
            return False
        d.add_env("inst", [(t0 - 0.01, 1.0), (t0 + 0.05, 0.12), (t_h - EPS, 0.12), (t_h, 1.0)])
        return True
    if kind == "drum_break":
        t0 = t_h - bar
        if not has_drums(ta.path) or not _flat_one(d.env["rest"], t0, t_h):
            return False
        d.add_env("rest", [(t0 - 0.02, 1.0), (t0 + 0.04, 0.0), (t_h - 0.03, 0.0), (t_h, 1.0)])
        return True
    if kind == "roll_in":
        if not _regular(ta, h - 2, h):
            return False
        j = ta.bar_beat_index(h)
        if j < 3:
            return False
        src0, src1 = float(ta.beats[j - 3]), float(ta.beats[j - 2])
        t0 = float(d.to_global(src1))
        if not _flat_one(d.env["inst"], t0, t_h):
            return False
        u = (t_h - t0) / 2                                   # one beat, global
        lp = Loop(src0, src1, "inst", t0, [u / 2, u / 2, u / 4, u / 4, u / 4, u / 4], u)
        lp.hp = [(t0, 0.0), (t_h, 0.55)]
        d.loops.append(lp)
        d.add_env("inst", [(t0 - EPS, 1.0), (t0, 0.0), (t_h - EPS, 0.0), (t_h, 1.0)])
        return True
    if kind == "filter_build":
        n = 4 if mood == "chill" else 2
        t0 = t_h - n * bar
        if any(not _flat_one(d.env[b], t0, t_h) for b in ("low", "mid")):
            return False
        d.add_env("low", [(t0, 1.0), (t0 + 0.6 * (t_h - t0), 0.3), (t_h - 0.06, 0.12), (t_h, 1.0)])
        d.add_env("mid", [(t0, 1.0), (t_h - 0.06, 0.75), (t_h, 1.0)])
        return True
    return False


def remix_set(decks, transitions, ctx, mood_name: str) -> int:
    """Place remix moments on every deck's solo stretch. ctx[i] is deck i's TrackContext.
    Returns how many were placed; each deck gets a `remix` list of (global time, kind)."""
    placed = 0
    turn = 0
    for k, d in enumerate(decks):
        d.remix = []
        c = ctx[k] if k < len(ctx) else None
        if c is None or c.vm is None:
            continue
        tr_in = transitions[k - 1] if k > 0 else None
        tr_out = transitions[k] if k < len(transitions) else None
        mood = (tr_out or tr_in).plan.extra.get("mood", mood_name) if (tr_out or tr_in) else mood_name
        mood = mood if mood in PER_SONG else "normal"
        ta = c.ta
        db = np.asarray(ta.downbeats, float)
        g_lo = tr_in.t_end if tr_in else float(d.g_start) + 20.0
        g_hi = tr_out.t_start if tr_out else float(d.g_end) - 20.0
        lo_bar = int(np.searchsorted(db, float(d.to_track(g_lo)))) + MARGIN_BARS
        hi_bar = int(np.searchsorted(db, float(d.to_track(g_hi)))) - MARGIN_BARS
        if hi_bar <= lo_bar:
            continue
        kinds = KINDS[mood]
        used: list[int] = []
        for h in _targets(c, lo_bar, hi_bar):
            if len(used) >= PER_SONG[mood]:
                break
            if any(abs(h - u) < GAP_BARS for u in used):
                continue
            for q in range(len(kinds)):
                kind = kinds[(turn + q) % len(kinds)]
                if _apply(kind, d, c, h, mood):
                    used.append(h)
                    d.remix.append((round(float(d.to_global(db[h])), 3), kind))
                    turn += 1
                    placed += 1
                    break
        if d.remix and tr_out is not None:
            what = ", ".join(f"{LABEL[kk]} at {int(t // 60)}:{int(t % 60):02d}" for t, kk in d.remix)
            tr_out.plan.reasons.append(f"while A played on its own: {what}")
    return placed
