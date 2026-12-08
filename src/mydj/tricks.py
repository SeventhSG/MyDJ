"""v4 transitions: short, varied DJ tricks instead of one long blend every time.

Ground rules (from listening feedback):
  - The incoming song always plays at its own speed. Nothing glides or ramps; the only
    audio ever retimed is a short loop of the outgoing song, matched to the incoming grid.
  - Two voices never overlap, and no line is cut or started halfway.
  - Transitions are short (2 to 8 bars), and the same move is not used twice in a row.

Moves:
  loop_roll        A's last bar loops and rolls shorter (1, 1/2, 1/4, 1/8) with a rising
                   high-pass while B's beat sneaks in underneath; B drops on a downbeat.
                   Flavor "stutter" loops A's last words instead of just its beat.
  vocal_over_loop  A's beat keeps looping while B's rapper starts over it a cappella;
                   B's own beat drops on the next phrase line.
  short_blend      4-bar EQ blend, only when the tempos already match within 4%
                   (B is held at A's tempo for its whole play time, never ramped).
  echo_out         A's last word echoes out on the beat, B drops at its hook.
"""

from __future__ import annotations

import numpy as np

from .keys import camelot_distance
from .planner import TransitionPlan, _section_starts
from .planner_vocal import TrackContext, _a_stop, _b_vox_on, _crossing_line

BASE = {"loop_roll": 3.0, "vocal_over_loop": 4.0, "short_blend": 2.5, "echo_out": 0.0}
MAX_LOOP_STRETCH = 0.15     # a one-bar loop retimed by up to 15% still sounds like a loop
MAX_VOCAL_LOOP_STRETCH = 0.06   # a looped voice retimed further than this sounds warped
MAX_BLEND_RATE = 0.04
BLEND_BARS = 4       # a whole song held 4% off its tempo is not audible as such


def next_vox_start(vm, t: float, limit: float) -> float | None:
    """First point at or after t where B's voice may begin: a phrase start or a line start."""
    from .vocals import phrase_start_in

    c = [x for x in [phrase_start_in(vm, t, limit)] if x is not None]
    c += [ln.start for ln in vm.lines if t <= ln.start <= limit]
    return min(c) if c else None


def _loop_unit(bar_a_g: float, bar_b: float) -> tuple[float, float]:
    """Pick the loop length on B's grid (half, one or two B bars) closest to A's bar."""
    best = (1.0, 9.0)
    for m in (0.5, 1.0, 2.0):
        f = bar_a_g / (bar_b * m)
        if abs(f - 1) < abs(best[1] - 1):
            best = (m, f)
    return best


def _bar_len(t, i: int) -> float:
    db = t.downbeats
    if 0 <= i < len(db) - 1:
        return float(db[i + 1] - db[i])
    return 240.0 / t.bpm


def plan_trick(a: TrackContext, b: TrackContext, history: list[TransitionPlan],
               a_rate: float = 1.0) -> TransitionPlan | None:
    ta, tb, vmA, vmB = a.ta, b.ta, a.vm, b.vm
    if vmA is None or vmB is None or ta.n_bars < 16 or tb.n_bars < 8:
        return None
    nA, nB = ta.n_bars, tb.n_bars
    beatA, beatB = 60.0 / ta.bpm, 60.0 / tb.bpm
    kd = camelot_distance(ta.camelot, tb.camelot)
    a_bounds = set(_section_starts(ta))
    hooks_b = {e for e, lab in b.entries if lab == "hook"}
    b_bounds = set(_section_starts(tb)) | hooks_b
    used = [p.technique for p in history]
    prev = history[-1] if history else None

    def variety(tech: str, flavor: str = "") -> float:
        pen = -(3.0 if tech == "echo_out" else 1.5) * used.count(tech)
        if prev is not None and prev.technique == tech:
            pen -= 6.0 if (prev.flavor == flavor or not flavor) else 4.0
        return pen

    def drop_bonus(d: int, label: str) -> tuple[float, str]:
        loud = d < len(tb.bar_energy_db) and tb.bar_energy_db[d] >= -6.0
        if label == "hook":
            return 4.0, f"B drops straight into its hook (bar {d})"
        if label == "verse":
            return 2.0 + (0.5 if loud else 0.0), f"B drops into a full section (bar {d})"
        return (1.0 if loud else -2.0), f"B drops at bar {d}"

    drops: dict[int, str] = {}
    for e, lab in b.entries:
        if e <= nB * 0.5 and e + 1 < len(tb.downbeats):
            drops.setdefault(e, lab)
    for e in (0, 4, 8):
        if e < len(tb.bar_energy_db) and tb.bar_energy_db[e] >= -6.0:
            drops.setdefault(e, "intro")
            break

    cands: list[TransitionPlan] = []
    for s in range(max(8, int(nA * 0.5)), nA - 1):
        # Rappers often end a line on an odd bar: any bar line where A's phrase ends is an exit.
        t_L = float(ta.downbeats[s])
        bar_a = _bar_len(ta, s - 1)
        exit_sc = (2.0 if s in a_bounds else 0.0 if s % 4 == 0 else -0.5) - 0.12 * (nA - s)
        exit_why = (f"A leaves on {'its section line' if s in a_bounds else 'a 4-bar line' if s % 4 == 0 else 'the end of a line'}"
                    f" at bar {s}")
        stop_ok, a_end, a_fade = _a_stop(vmA, t_L, beatA)
        from .vocals import phrase_end_in
        stutter_ok = (phrase_end_in(vmA, t_L - 2 * beatA, t_L + 0.12) is not None
                      and any(ln.end > t_L - 2 * beatA and ln.start < t_L - 0.3 * beatA for ln in vmA.lines)
                      and _crossing_line(vmA, t_L) is None)
        a_loud = ta.bar_energy_db[s - 1] >= -9.0
        if min(ta.bar_energy_db[s - 2:s]) < -9.0:
            continue    # A has already faded: leaving here would play dead air before the move

        for d, lab in drops.items():
            bar_b = _bar_len(tb, d)
            m, f = _loop_unit(bar_a / a_rate, bar_b)
            dsc, dwhy = drop_bonus(d, lab)
            b_on = _b_vox_on(tb, vmB, float(tb.downbeats[d]))
            b_sc = 1.0 if b_on is not None else -2.0
            loop_fits = abs(f - 1) <= MAX_LOOP_STRETCH and a_loud

            # loop_roll: total length is 4 loop units.
            stutter_fits = stutter_ok and abs(f - 1) <= MAX_VOCAL_LOOP_STRETCH
            if loop_fits and (stop_ok or stutter_fits):
                flavor = "stutter" if stutter_fits else "beat"
                sc = BASE["loop_roll"] + exit_sc + dsc + b_sc - 15 * abs(f - 1) + variety("loop_roll", flavor)
                sc += 1.0 if flavor == "stutter" else 0.0
                why = [exit_why,
                       "A's last words stutter and roll faster" if flavor == "stutter"
                       else "A's last bar loops and rolls 1, 1/2, 1/4, 1/8 with a rising high-pass",
                       "B's beat sneaks in under the loop, bass held back", dwhy]
                cands.append(TransitionPlan(
                    "loop_roll", s, d, int(round(4 * m)), 1.0, round(abs(f - 1) * 100, 1), kd, round(sc, 2), why,
                    entry_label=lab, a_vox_end=a_end if flavor == "beat" else None, b_vox_on=b_on,
                    a_vox_fade=a_fade, flavor=flavor, extra={"m": m}))

            # echo_out: A's last word echoes, B drops on the beat after.
            if stop_ok:
                sc = BASE["echo_out"] + exit_sc + dsc + b_sc + variety("echo_out")
                cands.append(TransitionPlan(
                    "echo_out", s, d, 0, 1.0, 0.0, kd, round(sc, 2),
                    [exit_why, "A's last word echoes out on the beat", dwhy],
                    entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="echo"))

        # vocal_over_loop: B's rapper starts over A's looping beat, B's beat drops n bars later.
        if stop_ok and a_loud:
            for d in sorted(b_bounds):
                for n in (4, 8):
                    v0 = d - n
                    if v0 < 0 or d + 1 >= len(tb.downbeats):
                        continue
                    t_v0 = float(tb.downbeats[v0])
                    v = next_vox_start(vmB, t_v0 - 1.5 * beatB, t_v0 + 1.0 * beatB)
                    if v is None or _crossing_line(vmB, v - 0.05) is not None:
                        continue
                    if float(np.mean(vmB.bar_activity[v0:d])) < 0.6:
                        continue
                    bar_b = _bar_len(tb, v0)
                    m, f = _loop_unit(bar_a / a_rate, bar_b)
                    if abs(f - 1) > MAX_LOOP_STRETCH:
                        continue
                    # A's voice must be gone before B's first word (global time, A's bar s at t_L).
                    a_off_g = (a_end - t_L) / a_rate + a_fade if a_end is not None else -99.0
                    if a_off_g + 0.05 > v - t_v0:
                        continue
                    sc = BASE["vocal_over_loop"] + exit_sc - 15 * abs(f - 1) + variety("vocal_over_loop")
                    why = [exit_why, f"A's beat loops while B's vocal comes in on its own for {n} bars"]
                    if v0 in hooks_b:
                        sc += 3.0
                        why.append(f"B's hook starts a cappella over A's beat (B bar {v0})")
                    if d in hooks_b or d in b_bounds:
                        sc += 1.5
                        why.append(f"B's beat drops on its phrase line (B bar {d})")
                    if n == 8:
                        sc -= 1.5
                    if kd >= 4:
                        sc -= 1.5
                    cands.append(TransitionPlan(
                        "vocal_over_loop", s, d, n, 1.0, round(abs(f - 1) * 100, 1), kd, round(sc, 2), why,
                        entry_label="hook" if v0 in hooks_b else "verse", acapella=True,
                        a_vox_end=a_end, b_vox_on=v - 0.03, a_vox_fade=a_fade, extra={"m": m}))

        # short_blend: only if B can be held at A's (played) tempo the whole time.
        a_played = ta.bpm * a_rate
        for r in (1.0, 2.0, 0.5):
            rate = a_played / (tb.bpm * r)
            L = BLEND_BARS
            if abs(rate - 1) > MAX_BLEND_RATE or s < L:
                continue
            s0 = s - L
            t0, tm = float(ta.downbeats[s0]), float(ta.downbeats[s - L // 2])
            if any(ln.start < tm and ln.end > tm - 0.1 for ln in vmA.lines) and \
                    phrase_end_in(vmA, t0 + beatA, tm) is None:
                continue
            a_end_b = phrase_end_in(vmA, t0 + beatA, tm)
            if a_end_b is None:
                ends = [ln.end for ln in vmA.lines if ln.end <= tm]
                a_end_b = max(ends) if ends else None
            nb = int(round(L / r))
            for d, lab in drops.items():
                b0 = max(0, d - nb)
                if b0 + nb >= len(tb.downbeats):
                    continue
                dsc, dwhy = drop_bonus(d, lab)
                sc = BASE["short_blend"] + exit_sc + 0.5 * dsc - 20 * abs(rate - 1) + variety("short_blend")
                if kd >= 3:
                    sc -= 2.0
                cands.append(TransitionPlan(
                    "short_blend", s0, b0, L, r, round(abs(rate - 1) * 100, 1), kd, round(sc, 2),
                    [exit_why, f"{L}-bar EQ blend, bass swapped halfway", dwhy,
                     f"B held {abs(rate - 1) * 100:.1f}% off its tempo for the whole song (no ramp)"],
                    entry_label=lab, a_vox_end=a_end_b, b_vox_on=None, a_vox_fade=0.3,
                    extra={"rate": rate, "drop": d}))
            break

    if not cands:
        return None
    best = max(cands, key=lambda p: p.score)
    best.reasons.append(f"tempos {ta.bpm * a_rate:.1f} -> {tb.bpm:.1f} BPM (B plays at its own speed"
                        + (")" if best.technique != "short_blend" else ", held, never ramped)"))
    best.reasons.append(f"keys {ta.camelot_str} -> {tb.camelot_str}, Camelot distance {kd}")
    return best


# --------------------------------------------------------------------------- placing on the timeline

def deck_rate(d) -> float:
    """Playback speed of a deck (1.0 unless it is held at another tempo)."""
    x0 = 0.5 * (d.in_start + d.in_end)
    return 10.0 / (float(d.to_global(x0 + 10.0)) - float(d.to_global(x0)))


def _gate_b_vox(bd, b, vm, planned: float | None, earliest: float) -> None:
    """Open B's voice at the planned point, or at its next phrase start after `earliest`."""
    von = float(bd.to_global(planned)) if planned is not None else -1e9
    if von < earliest:
        t = float(bd.to_track(earliest))
        nxt = next_vox_start(vm, t, b.duration)
        von = float(bd.to_global(nxt - 0.03)) if nxt is not None else float(bd.g_end) + 1.0
        von = max(von, earliest)
    bd.add_env("vox", [(von - 0.02, 0.0), (von, 1.0)])


def _a_voice_off(a_deck, p) -> float:
    if p.a_vox_end is None:
        return -1e9
    f0 = float(a_deck.to_global(p.a_vox_end))
    from .vocals import get_vocal_map

    vm = get_vocal_map(a_deck.ta.path, a_deck.ta)
    nxt = [ln.start for ln in vm.lines if ln.start > p.a_vox_end + 0.01]
    fade = p.a_vox_fade if not nxt else max(0.02, min(p.a_vox_fade, nxt[0] - p.a_vox_end - 0.02))
    f1 = float(a_deck.to_global(p.a_vox_end + fade))
    a_deck.add_env("vox", [(f0, 1.0), (f1, 0.0)])
    return f1


def attach_trick(a_deck, b, p: TransitionPlan):
    """Returns (B deck, transition start, transition end) in global seconds."""
    from .render import Deck, Loop, _attach_echo_out
    from .vocals import get_vocal_map

    a = a_deck.ta
    vm_b = get_vocal_map(b.path, b)
    s, d = p.a_start_bar, p.b_start_bar
    eps = 0.004

    if p.technique == "echo_out":
        a_off = _a_voice_off(a_deck, p)
        p.a_vox_end, keep = None, p.b_vox_on
        p.b_vox_on = None
        bd = _attach_echo_out(a_deck, b, s, p)
        _gate_b_vox(bd, b, vm_b, keep, max(a_off + 0.05, float(bd.to_global(b.downbeats[d])) - 1.5 * 60 / b.bpm))
        p.b_vox_on = keep
        return bd, float(a_deck.to_global(a.downbeats[s])), float(bd.to_global(b.downbeats[d]))

    if p.technique == "short_blend":
        s0, L, r = s, p.length_bars, p.tempo_ratio
        rate = p.extra["rate"]
        G0, G1 = float(a_deck.to_global(a.downbeats[s0])), float(a_deck.to_global(a.downbeats[s0 + L]))
        tm = float(a_deck.to_global(a.downbeats[s0 + L // 2]))
        nb = int(round(L / r))
        db0 = float(b.downbeats[d])
        real_rate = (float(b.downbeats[d + nb]) - db0) / (G1 - G0)
        bd = Deck(b, in_start=db0, in_end=b.duration,
                  anchors=[(db0, G0), (b.duration, G0 + (b.duration - db0) / real_rate)])
        a_deck.in_end = a.downbeats[s0 + L] + 0.01
        span, hb = G1 - G0, 0.5 * (G1 - G0) / (L * 4)
        bd.add_env("gain", [(G0, 0.0), (G0 + 0.15 * span, 0.7), (G0 + 0.3 * span, 1.0)])
        bd.add_env("low", [(tm - hb, 0.0), (tm + hb, 1.0)])
        bd.add_env("mid", [(G0, 0.3), (tm, 1.0)])
        bd.add_env("high", [(G0, 0.5), (tm, 1.0)])
        a_deck.add_env("low", [(tm - hb, 1.0), (tm + hb, 0.0)])
        a_deck.add_env("mid", [(tm, 1.0), (G1 - 0.1 * span, 0.35)])
        a_deck.add_env("high", [(tm + 0.1 * span, 1.0), (G1, 0.3)])
        a_deck.add_env("gain", [(G1 - 0.3 * span, 1.0), (G1, 0.0)])
        a_off = _a_voice_off(a_deck, p) if p.a_vox_end is not None else G0
        _gate_b_vox(bd, b, vm_b, None, a_off + 0.05)
        return bd, G0, G1

    # Loop moves: A stops on bar s, a loop of A's last bar runs on B's grid, B drops after it.
    t_L = float(a_deck.to_global(a.downbeats[s]))
    src1 = float(a.downbeats[s])
    bar_a = float(a.downbeats[s] - a.downbeats[s - 1])
    beat_b = 60.0 / b.bpm
    m = p.extra["m"]
    a_deck.in_end = src1 + 0.01
    a_deck.add_env("gain", [(t_L - eps, 1.0), (t_L + eps, 0.0)])

    if p.technique == "loop_roll":
        bar_b = float(b.downbeats[d + 1] - b.downbeats[d])
        U = bar_b * m
        if p.flavor == "stutter":
            h = U / 2
            pattern = [h] * 4 + [h / 2] * 4 + [h / 4] * 8
            loop = Loop(src1 - bar_a / 2, src1, "full", t_L, pattern, h)
        else:
            pattern = [U, U, U / 2, U / 2, U / 4, U / 4] + [U / 8] * 4
            loop = Loop(src1 - bar_a, src1, "inst", t_L, pattern, U)
            _a_voice_off(a_deck, p)
        t_D = t_L + 4 * U
        loop.hp = [(t_L + 2 * U, 0.0), (t_D, 0.9)]
        a_deck.loops.append(loop)
        drop = float(b.downbeats[d])
        start = max(0.0, drop - (t_D - t_L))
        bd = Deck(b, in_start=start, in_end=b.duration, offset=t_D - drop)
        bd.add_env("gain", [(t_L, 0.0), (t_L + 2 * U, 0.7), (t_D - eps, 0.75), (t_D, 1.0)])
        bd.add_env("low", [(t_D - eps, 0.0), (t_D, 1.0)])
        bd.add_env("mid", [(t_L, 0.4), (t_D - eps, 0.6), (t_D, 1.0)])
        bd.add_env("high", [(t_L, 0.6), (t_D, 1.0)])
        earliest = t_D + 0.02 if p.flavor == "stutter" else t_D - 1.5 * beat_b
        # Nothing of B's voice under the loop, whatever the plan said.
        planned = p.b_vox_on if p.b_vox_on is not None and p.b_vox_on >= drop - 1.5 * beat_b else None
        _gate_b_vox(bd, b, vm_b, planned, earliest)
        return bd, t_L, t_D

    if p.technique == "vocal_over_loop":
        n = p.length_bars
        v0 = d - n
        bar_b = float(b.downbeats[v0 + 1] - b.downbeats[v0])
        U = bar_b * m
        count = int(round(n / m))
        pattern = [U] * (count - 1) + [U / 2, U / 2]
        t_D = t_L + float(b.downbeats[d] - b.downbeats[v0])
        # Fill exactly to B's drop (B's real bars may differ a hair from the unit).
        pattern[-1] += (t_D - t_L) - sum(pattern)
        loop = Loop(src1 - bar_a, src1, "inst", t_L, pattern, U)
        loop.hp = [(t_D - U / 2, 0.0), (t_D, 0.6)]
        a_deck.loops.append(loop)
        a_off = _a_voice_off(a_deck, p)
        drop = float(b.downbeats[d])
        start = max(0.0, min(float(b.downbeats[v0]), p.b_vox_on - 0.3))
        bd = Deck(b, in_start=start, in_end=b.duration, offset=t_D - drop)
        bd.add_env("inst", [(t_D - eps, 0.0), (t_D, 1.0)])
        _gate_b_vox(bd, b, vm_b, p.b_vox_on, a_off + 0.05)
        return bd, t_L, t_D

    raise ValueError(p.technique)
