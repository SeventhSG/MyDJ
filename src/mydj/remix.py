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

The big ones (normal and hype; never on soft songs):

  big_drop      a build-up into a chorus or a drop: the beat before it repeats in bars, halves,
                beats and eighths under a climbing high-pass and a noise riser, the hook's first
                word stutters over the last bar, half a beat of nothing, then the whole song
                slams back on the one with a sub boom tuned to the song's key and a crash
  fake_drop     (hype) the same build, but on the one only the voice comes in, singing the hook
                alone for a bar; the beat and the boom land a bar later
  run_back      (hype) after a big drop the hook plays again: a one-bar roll at the end of the
                chorus, a hit, and the chorus once more in place of the section that follows

Rules: never within eight bars of a transition, never twice in sixteen bars, never on a band
or fader a transition already moves, and only on bars that have what the trick needs (a voice
for a drop-out, a split drum stem for a drum break, a machine-tight grid for a roll). Every
moment ends exactly on the target bar's downbeat, at full level: heavy, but in time.
"""
from __future__ import annotations

import numpy as np

# Moments per song, and which tricks, by mood (chill only filters).
# 2026-12-17 listening: "mid song it just stopped the beat ... I couldn't hear the bass". Two
# moments in every song was a habit, not a moment: a normal set gets one small one every other
# song, and never the bar without drums or the two bars without bass.
PER_SONG = {"chill": 1, "normal": 1, "hype": 1}   # hype had 3 until 2026-12-29
SONG_GAP = {"chill": 2, "normal": 2, "hype": 2}   # songs from one small moment to the next
KINDS = {"chill": ("filter_build",),
         "normal": ("roll_in", "drop_out", "bass_ride"),
         "hype": ("bass_ride", "filter_build", "roll_in", "drop_out")}
MARGIN_BARS = 8          # keep clear of the transitions on both sides
GAP_BARS = 16            # between two moments in one song
EPS = 0.004
LABEL = {"drop_out": "beat drops out", "drum_break": "drum break", "roll_in": "beat roll",
         "filter_build": "filter build", "bass_ride": "bass down, then back on the hook",
         "big_drop": "build-up and big drop",
         "fake_drop": "fake drop (the voice alone, then the beat)", "run_back": "ran the hook back"}
# Big drops per song by mood, and how loud their riser and boom are.
BIG_PER_SONG = {"chill": 0, "normal": 1, "hype": 1}   # normal: only on hype songs, five songs apart at least
RISER = {"normal": 0.08, "hype": 0.1}
BOOM = {"normal": 0.22, "hype": 0.28}
# Hype sets (2026-12-12, "big drops sometimes, and other methods too"): songs between two big
# moments, by how hype the song itself is. The songs in between get the small moments.
BIG_EVERY = {"hype": 3, "groove": 5}
# Rolls share one ration with the handovers ("we use roll a lot", 2026-12-24: 48 rolls in 117
# songs, half of them here): none in a song within this many songs of another roll.
ROLL_GAP = 4
ROLL_MOVES = ("roll_drop", "loop_roll")
RUN_BACK_EVERY = 6       # songs between two run-backs (hype only): a showpiece, not a habit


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
    if kind == "bass_ride":
        # A DJ's hand on the bass knob: it eases down over the last two bars before the hook and
        # comes back on the one a touch harder than before, settling over a bar.
        t0 = t_h - 2 * bar
        if not _flat_one(d.env["low"], t0, t_h + bar):
            return False
        # A hand on the knob, not a kill: the bass dips by half, never out of the room.
        d.add_env("low", [(t0, 1.0), (t_h - beat, 0.55), (t_h - EPS, 0.5), (t_h, 1.1), (t_h + bar, 1.0)])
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


def _sung(vm, s0: float, s1: float) -> float:
    """Share of [s0, s1] (track seconds) with a vocal line in it."""
    if s1 <= s0:
        return 0.0
    return sum(max(0.0, min(ln.end, s1) - max(ln.start, s0)) for ln in vm.lines) / (s1 - s0)


def _crosses(vm, s: float, margin: float = 0.25) -> bool:
    """True when a vocal line runs through track time s (more than `margin` on both sides)."""
    return any(ln.start < s - margin and ln.end > s + margin for ln in vm.lines)


def _busy(d, t0: float, t1: float) -> bool:
    """A loop or a platter of this deck already plays near [t0, t1]."""
    return any(x.start < t1 + 1.0 and x.end > t0 - 1.0 for x in [*d.loops, *d.platters])


def _root_hz(ta) -> float:
    """The song's root note between 40 and 80 Hz, for the boom."""
    f = 32.703 * 2 ** ((int(getattr(ta, "key_pc", 9)) % 12) / 12)
    return f * 2 if f < 40 else f


ROLL = {2: [0.5, 0.5, 0.25, 0.25] + [0.125] * 4,                   # in bars: halves, beats, eighths
        4: [1.0, 1.0, 0.5, 0.5, 0.25, 0.25] + [0.125] * 4}
STUTTER = {2: [0.25] * 4 + [0.125] * 4 + [0.0625] * 8,             # beats, eighths, sixteenths
           1: [0.125] * 4 + [0.0625] * 8}
# How a build-up gets to the drop. They take turns across the set, so no two drops in a row
# sound alike (Ozan, 2026-12-12: the same build every time gets boring).
STYLES = ("roll", "dip", "stutter", "brake", "scratch", "spinback")
STYLE_LABEL = {"roll": "beat roll", "dip": "bass dip", "stutter": "stutter loop", "brake": "record brake",
               "scratch": "scratch", "spinback": "spinback"}
SLAM = 1.3               # bass on the drop's first bar, against 1.0 (it settles over two bars)


def _trim(pat: list[float], gap: float) -> list[float]:
    pat = list(pat)
    while gap > 1e-6 and pat and pat[-1] <= gap + 1e-6:
        gap -= pat.pop()
    return pat


def _hook_word(c, h: int) -> float | None:
    """Track time where the hook's first word starts, if it starts on the hook's downbeat
    (give or take a beat)."""
    db = c.ta.downbeats
    s_h = float(db[h])
    beat_t = (s_h - float(db[h - 1])) / 4
    for w in c.words or []:
        if s_h - 0.5 * beat_t <= w.start <= s_h + beat_t:
            return float(w.start)
    ln = next((ln for ln in c.vm.lines if s_h - 0.5 * beat_t <= ln.start <= s_h + beat_t), None)
    return float(ln.start) if ln is not None else None


def _chop(d, c, h: int, b0: int, t_gap: float) -> bool:
    """The hook's first word, stuttered over the build's last bar (beats, then eighths), when
    nobody sings there."""
    from .render import Loop

    ta, vm = c.ta, c.vm
    db = ta.downbeats
    s_h, s_l = float(db[h]), float(db[h - 1])
    beat_t = (s_h - s_l) / 4
    if _sung(vm, s_l, s_h) > 0.2:
        return False
    start = _hook_word(c, h)
    if start is None:
        return False
    t_l = float(d.to_global(s_l))
    beat_g = (float(d.to_global(s_h)) - t_l) / 4
    pat = [beat_g, beat_g, beat_g / 2, beat_g / 2, beat_g / 2, beat_g / 2]
    while pat and t_l + sum(pat) > t_gap + 1e-3:
        pat.pop()
    if len(pat) < 3:
        return False
    lp = Loop(start - 0.01, start - 0.01 + beat_t, "vox", t_l, pat, beat_g)
    lp.hp = [(t_l, 0.0), (t_gap, 0.35)]
    d.loops.append(lp)
    return True


def _build(style: str, d, c, h: int, land: int, mood: str, lo_bar: int) -> tuple[float, float] | None:
    """Lay one build-up into bar h. Returns (build start, gap start) in global seconds, or None
    when this song cannot take this style there. Every style ends in a real gap before `land`."""
    from .render import Loop, Platter

    ta, vm = c.ta, c.vm
    db = ta.downbeats
    bar_t = float(db[h] - db[h - 1])
    t_h, t_land = float(d.to_global(db[h])), float(d.to_global(db[land]))
    bar = t_h - float(d.to_global(db[h - 1]))
    beat = bar / 4
    gap = 0.25 if mood == "hype" else 0.125                 # bars of nothing before the hit
    riser = RISER.get(mood, 0.08)
    if style in ("roll", "stutter"):
        if style == "roll":
            nb = 4 if mood == "hype" and h - 4 >= lo_bar and 4 * bar_t <= 6.5 else 2
        else:
            nb = 2 if 2 * bar_t <= 5.0 else 1
        b0 = h - nb
        if b0 < max(1, lo_bar) or not _regular(ta, b0, land + 1):
            return None
        try:
            from .structure import analyse
            if not analyse(c).can_loop(b0):
                return None
        except Exception:  # noqa: BLE001
            pass
        t0 = float(d.to_global(db[b0]))
        if _busy(d, t0, t_land) or not _flat_one(d.env["inst"], t0, t_land + 0.5) or not _flat_one(d.env["gain"], t0, t_land + 0.5):
            return None
        if style == "roll":
            pat = _trim(ROLL[nb], gap)
            t_gap = t0 + sum(pat) * bar
            unit = float(d.to_global(db[b0 + 1])) - t0
            lp = Loop(float(db[b0]), float(db[b0 + 1]), "inst", t0, [x * bar for x in pat], unit)
            lp.hp = [(t0, 0.0), (t_gap, 0.85)]
            d.loops.append(lp)
            d.add_env("inst", [(t0 - EPS, 1.0), (t0, 0.0), (t_land - EPS, 0.0), (t_land, 1.0)])
            _chop(d, c, h, b0, t_gap)
        else:
            # Beat and voice together: the build bar's first beat, faster and faster. It starts on
            # the very audio the song was playing, so no word is cut where it begins.
            pat = _trim(STUTTER[nb], gap)
            t_gap = t0 + sum(pat) * bar
            beat_t = bar_t / 4
            lp = Loop(float(db[b0]), float(db[b0]) + beat_t, "full", t0, [x * bar for x in pat], beat)
            lp.hp = [(t0, 0.0), (t_gap, 0.6)]
            d.loops.append(lp)
            d.add_env("gain", [(t0 - EPS, 1.0), (t0, 0.0), (t_land - EPS, 0.0), (t_land, 1.0)])
        d.platters.append(Platter("riser", t0, t_gap - t0, _root_hz(ta), gain=riser))
        return t0, t_gap
    t_gap = t_land - gap * bar
    if style in ("brake", "spinback"):
        # The song plays on while its bass drains for a bar, then the record is stopped (or
        # thrown back) and the drop lands the moment it ends: no waiting in silence after it.
        rng = np.random.default_rng(int(t_land * 1000) & 0xFFFFFF)
        n_beats = float(rng.choice([1.0, 1.5, 2.0])) if style == "brake" else float(rng.choice([1.0, 1.5]))
        tb = t_land - n_beats * beat
        t_gap = t_land
        t0 = tb - bar
        if t0 < float(d.to_global(db[max(0, lo_bar)])) or _busy(d, t0, t_land):
            return None
        if not all(_flat_one(d.env[k], t0, t_land + 0.5) for k in ("gain", "low")):
            return None
        d.platters.append(Platter(style, tb, t_land - tb, float(d.to_track(tb)), "full", gain=0.95))
        d.add_env("low", [(t0, 1.0), (tb, 0.15)])
        d.add_env("gain", [(tb - EPS, 1.0), (tb, 0.0), (t_land - EPS, 0.0), (t_land, 1.0)])
        return t0, t_gap
    if style == "dip":
        # The energy dip DJs use before a peak, with no synth layer: the bass drops out for the
        # last two bars (one when bars are long) while drums and voice play on, then half a beat
        # of nothing, and the hook slams back with its bass.
        nb = 2 if 2 * bar_t <= 5.0 else 1
        if h - nb < max(1, lo_bar) or not _regular(ta, h - nb, land + 1):
            return None
        t0 = float(d.to_global(db[h - nb]))
        t_gap = t_land - 0.5 * beat
        if _busy(d, t0, t_land) or not all(_flat_one(d.env[k], t0, t_land + 0.5) for k in ("gain", "low")):
            return None
        d.add_env("low", [(t0, 1.0), (t0 + beat, 0.0), (t_land - EPS, 0.0)])
        d.add_env("gain", [(t_gap - EPS, 1.0), (t_gap, 0.0), (t_land - EPS, 0.0), (t_land, 1.0)])
        return t0, t_gap
    if style == "scratch":
        # The last bar: the beat runs on with its bass draining while the hook's first word is
        # chirp-scratched over it, straight into the hook for real.
        s_l = float(db[h - 1])
        word = _hook_word(c, h)
        if word is None or _sung(vm, s_l, float(db[h])) > 0.2 or not _regular(ta, h - 1, land + 1):
            return None
        t0 = float(d.to_global(s_l))
        if t0 < float(d.to_global(db[max(0, lo_bar)])) or _busy(d, t0, t_land):
            return None
        if not all(_flat_one(d.env[k], t0, t_land + 0.5) for k in ("gain", "low", "vox")):
            return None
        t_gap = t_land
        d.platters.append(Platter("scratch", t0, t_land - t0, word - 0.02, "vox", beat,
                                  amp=min(0.25, beat / 2), gain=0.9, style="chirp"))
        d.add_env("low", [(t0, 1.0), (t_gap, 0.1)])
        d.add_env("vox", [(t0 - EPS, 1.0), (t0, 0.0), (t_land - EPS, 0.0), (t_land, 1.0)])
        return t0, t_gap
    return None


def _quiet_gap(d, c, t_gap: float, t_land: float) -> None:
    """Make the breath before the drop really quiet: the voice too, unless a word runs through
    it (a cut word is worse than a busy gap). Nikotini hit hardest, at -76 dB there."""
    if t_land - t_gap < 0.05 or _crosses(c.vm, float(d.to_track(t_gap)), 0.05):
        return
    if _flat_one(d.env["vox"], t_gap - 0.5, t_land - 0.5):
        d.add_env("vox", [(t_gap - 0.015, 1.0), (t_gap, 0.0), (t_land - EPS, 0.0), (t_land, 1.0)])


def _slam(d, t_land: float, bar: float) -> None:
    """The bass comes back on the drop harder than it was, and settles over two bars."""
    pts = d.env["low"]
    # The build's own last point sits EPS before the drop. It used to count as someone else's
    # move here, so after a bass dip the bass stayed out for the rest of the song (2026-12-31).
    before = [v for t, v in pts if t < t_land - EPS / 2]
    lo = before[-1] if before else 1.0
    if any(t_land - EPS / 2 <= t <= t_land + 2 * bar + 2.0 for t, _ in pts):
        # A transition moves the bass right after: no extra slam, but never leave it down.
        if lo < 1.0 and not any(abs(t - t_land) <= EPS / 2 for t, _ in pts):
            d.add_env("low", [(t_land - EPS, lo), (t_land, 1.0)])
        return
    d.add_env("low", [(t_land - EPS, lo), (t_land, SLAM), (t_land + 2 * bar, 1.0)])


def _big(kind: str, d, c, h: int, mood: str, lo_bar: int, style: str) -> bool:
    """big_drop or fake_drop onto the hook at bar h, built in the given style."""
    from .levels import inst_bars, quiet
    from .render import Platter
    from .stems import has_drums

    ta, vm = c.ta, c.vm
    db = ta.downbeats
    if h < 2 or h + 2 >= len(db) or not has_drums(ta.path):
        return False
    bar_t = float(db[h] - db[h - 1])
    land = h + 1 if kind == "fake_drop" else h
    if kind == "fake_drop" and (bar_t > 2.6 or _sung(vm, float(db[h]), float(db[land])) < 0.7):
        return False                     # needs a voice through the a cappella bar, and not a slow one
    lb = inst_bars(ta)
    if quiet(lb, [h - 1], -8.0) or quiet(lb, [h, land], -6.0):
        return False                     # nothing to build from, or nothing to land on
    if kind == "fake_drop" and style != "roll":
        return False
    got = _build(style, d, c, h, land, mood, lo_bar)
    if got is None:
        return False
    t0, t_gap = got
    t_land = float(d.to_global(db[land]))
    if kind == "fake_drop":
        t_h = float(d.to_global(db[h]))
        d.env["inst"] = [p for p in d.env["inst"] if not abs(p[0] - t_h) < 2 * EPS]
        d.add_env("inst", [(t_land - EPS, 0.0), (t_land, 1.0)])
    else:
        _quiet_gap(d, c, t_gap, t_land)
    bar = t_land - float(d.to_global(db[land - 1]))
    _slam(d, t_land, bar)
    if style != "dip":                   # the dip lands on the song's own bass, no synth boom
        d.platters.append(Platter("impact", t_land, 2.5, _root_hz(ta), gain=BOOM.get(mood, 0.22)))
    d.remix.append((round(t_land, 3), kind, round(t0, 3), style))
    return True


def _run_back(d, c, h: int, hi_bar: int, mood: str) -> int | None:
    """After the hook at h, play it again in place of the section that follows. Returns the bar
    where the song carries on, or None."""
    from .render import Loop, Platter

    ta, vm = c.ta, c.vm
    db = ta.downbeats
    try:
        from .structure import analyse
        st = analyse(c)
    except Exception:  # noqa: BLE001 - needs the structure to know where the hook ends
        return None
    lab = st.label(h)
    e = h
    while e < len(st.labels) and st.label(e) == lab and e - h < 16:
        e += 1
    L = e - h
    if L not in (8, 16) or e + L > hi_bar or e + L + 1 >= len(db):
        return None
    if not (st.starts_section(e) and (st.starts_section(e + L) or st.on_phrase(e + L))):
        return None
    if any(st.fading[b] for b in range(h, e + L)) or not _regular(ta, h, e):
        return None
    # No word cut at either join: where the hook ends, and where the song carries on.
    if _crosses(vm, float(db[e])) or _crosses(vm, float(db[e + L])):
        return None
    t1, t_e, t_back = (float(d.to_global(db[k])) for k in (e - 1, e, e + L))
    if _busy(d, t1, t_back) or not _flat_one(d.env["gain"], t_e, t_back) or not _flat_one(d.env["inst"], t1, t_e):
        return None
    # One bar of roll on the hook's last bar (the voice carries on over it), then the hit.
    bar = t_e - t1
    lp = Loop(float(db[e - 1]), float(db[e]), "inst", t1, [x * bar for x in (0.25, 0.25, 0.125, 0.125, 0.125)],
              bar)
    lp.hp = [(t1, 0.2), (t1 + 0.875 * bar, 0.85)]
    d.loops.append(lp)
    d.add_env("inst", [(t1 - EPS, 1.0), (t1, 0.0), (t_e - EPS, 0.0), (t_e, 1.0)])
    d.platters.append(Platter("riser", t1, 0.875 * bar, _root_hz(ta), gain=RISER.get(mood, 0.08)))
    # The hook again, the whole song with its voice, while the deck itself is silent.
    d.loops.append(Loop(float(db[h]), float(db[e]), "full", t_e, [t_back - t_e], t_back - t_e))
    d.add_env("gain", [(t_e - EPS, 1.0), (t_e, 0.0), (t_back - EPS, 0.0), (t_back, 1.0)])
    d.platters.append(Platter("impact", t_e, 2.5, _root_hz(ta), gain=BOOM.get(mood, 0.22)))
    d.remix.append((round(t_e, 3), "run_back", round(t1, 3), "roll"))
    return e + L


def _breakdowns(d, c, lo_bar: int, hi_bar: int) -> None:
    """The bass sits a little lower through a breakdown or a bridge and comes back with the next
    section, the way a DJ rides the low knob between the big parts."""
    try:
        from .structure import analyse
        st = analyse(c)
    except Exception:  # noqa: BLE001
        return
    db = c.ta.downbeats
    b = lo_bar
    while b < hi_bar:
        if st.label(b) in ("breakdown", "bridge") and st.starts_section(b):
            e = b
            while e < hi_bar and st.label(e) == st.label(b):
                e += 1
            if e - b >= 4 and e + 1 < len(db):
                t0, t1 = float(d.to_global(db[b])), float(d.to_global(db[e]))
                bar = (t1 - t0) / (e - b)
                if _flat_one(d.env["low"], t0, t1):
                    d.add_env("low", [(t0, 1.0), (t0 + bar, 0.7), (t1 - bar, 0.7), (t1 - EPS, 0.7), (t1, 1.0)])
            b = e
        else:
            b += 1


def remix_set(decks, transitions, ctx, mood_name: str, energy=None) -> int:
    """Place remix moments on every deck's solo stretch. ctx[i] is deck i's TrackContext.
    Returns how many were placed; each deck gets a `remix` list of (global time, kind)."""
    placed = 0
    turn = 0
    big_turn = 0
    style_turn = 0
    last_run = -RUN_BACK_EVERY
    last_big = -2
    last_small = -99
    last_roll = -99
    # Which songs are hype themselves (against the rest of this set): in a normal set only they
    # get a big drop; in a hype set every song with a beat can.
    try:
        from .genre import vibe
        from .mood import track_energy
        if energy is not None and len(energy) == len(decks):
            en = energy
        else:
            en = track_energy([d.ta for d in decks]) if len(decks) > 1 else np.zeros(len(decks))
        vibes = [vibe(d.ta, ctx[i].vm if i < len(ctx) and ctx[i] is not None else None, float(en[i]))
                 for i, d in enumerate(decks)]
    except Exception:  # noqa: BLE001
        vibes = ["groove"] * len(decks)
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
        if tr_out and tr_out.plan.extra.get("vocal_reply"):
            g_hi = min(g_hi, tr_out.plan.extra["tease"][0])
        lo_bar = int(np.searchsorted(db, float(d.to_track(g_lo)))) + MARGIN_BARS
        hi_bar = int(np.searchsorted(db, float(d.to_track(g_hi)))) - MARGIN_BARS
        if hi_bar <= lo_bar:
            continue
        kinds = KINDS[mood]
        used: list[int] = []
        targets = _targets(c, lo_bar, hi_bar)
        # The big moments first, on the song's biggest payoffs; never on soft songs.
        try:
            from .mood import soft
            gentle = bool(soft(ta, c.vm))
        except Exception:  # noqa: BLE001
            gentle = False
        big = 0
        near = transitions[max(0, k - ROLL_GAP):k + ROLL_GAP]
        rolled = k - last_roll < ROLL_GAP or any(t.plan.technique in ROLL_MOVES for t in near)
        _breakdowns(d, c, lo_bar, hi_bar)
        allowed = (mood == "hype" and vibes[k] in BIG_EVERY and k - last_big >= BIG_EVERY[vibes[k]]) or \
                  (mood == "normal" and vibes[k] == "hype" and k - last_big >= 5)
        if not gentle and allowed and BIG_PER_SONG.get(mood, 0):
            for h in targets:
                if big >= BIG_PER_SONG[mood]:
                    break
                if any(abs(h - u) < GAP_BARS for u in used):
                    continue
                kind = "fake_drop" if mood == "hype" and big_turn % 4 == 3 else "big_drop"
                done = False
                for q in range(len(STYLES)):
                    style = STYLES[(style_turn + q) % len(STYLES)]
                    if style == "roll" and rolled:
                        continue
                    if _big(kind, d, c, h, mood, lo_bar, style) or (
                            kind != "big_drop" and _big("big_drop", d, c, h, mood, lo_bar, style)):
                        style_turn = (style_turn + q + 1) % len(STYLES)
                        if style == "roll":
                            last_roll, rolled = k, True
                        done = True
                        break
                if not done:
                    continue
                used.append(h)
                big += 1
                big_turn += 1
                last_big = k
                placed += 1
                if mood == "hype" and k - last_run >= RUN_BACK_EVERY:
                    back = _run_back(d, c, h, hi_bar, mood)
                    if back is not None:
                        used += [back - 1, back]
                        last_run = k
                        placed += 1
        # A hype song with no big drop can still run its hook back: another kind of moment.
        if (mood == "hype" and not big and not gentle and vibes[k] in BIG_EVERY
                and k - last_run >= RUN_BACK_EVERY):
            for h in targets:
                back = _run_back(d, c, h, hi_bar, mood)
                if back is not None:
                    used += [h, back - 1, back]
                    last_run = k
                    placed += 1
                    break
        for h in targets:
            if len(used) >= PER_SONG[mood] + big or k - last_small < SONG_GAP[mood]:
                break
            if any(abs(h - u) < GAP_BARS for u in used):
                continue
            if rolled and kinds[turn % len(kinds)] == "roll_in":
                turn += 1                # leave the song alone, not one more dropped beat or bass
                last_small = k
                break
            for q in range(len(kinds)):
                kind = kinds[(turn + q) % len(kinds)]
                if kind == "roll_in" and rolled:
                    continue
                if _apply(kind, d, c, h, mood):
                    used.append(h)
                    d.remix.append((round(float(d.to_global(db[h])), 3), kind, round(float(d.to_global(db[max(0, h - 2)])), 3), ""))
                    turn += 1
                    placed += 1
                    last_small = k
                    if kind == "roll_in":
                        last_roll, rolled = k, True
                    break
        if d.remix and tr_out is not None:
            d.remix.sort()
            what = ", ".join(f"{LABEL[kk]}{f' ({STYLE_LABEL[st]})' if st in STYLE_LABEL and kk != 'run_back' else ''}"
                             f" at {int(t // 60)}:{int(t % 60):02d}" for t, kk, _, st in d.remix)
            tr_out.plan.reasons.append(f"while A played on its own: {what}")
    return placed
