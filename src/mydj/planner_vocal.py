"""Vocal-aware transition planning (needs vocal stems).

The rules a rap or pop DJ follows, written down:
  - Two vocals never play at once. A's line finishes, then B's vocals come in.
  - Never cut a line in half, never start one halfway through. Pickups (words that lead
    into the downbeat) count as part of the line they start.
  - The main move is "beat under": B's instrumental comes in under A's last line with its
    bass held back, then on a phrase line A leaves and B's vocals and bass land together.
    If A is rapping during the overlap, A's own beat drops out so A's vocal rides over
    B's beat (the acapella moment) instead of two beats fighting.
  - Bring B in at its hook when that is the strongest entry; skip a long intro.
  - Keep time-stretching small, because stretched voices sound wrong sooner than drums.
  - If tempos are too far apart, echo A out on the end of a line and drop B at its hook.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .analysis import TrackAnalysis
from .keys import camelot_distance
from .planner import TransitionPlan, _density, _section_starts, plan_transition, tempo_relation

MAX_VOCAL_STRETCH = 0.06
MAX_GLIDE = 0.18   # tempo gap a glide blend can bridge (each song moves toward the other)
ENTRY_BONUS = {"hook": 4.0, "hook-half": 1.5, "verse": 2.0, "intro": 2.0}
LENGTH_BONUS = {2: -1.0, 4: 0.5, 8: 1.0, 16: -0.5}


@dataclass
class TrackContext:
    ta: TrackAnalysis
    vm: object | None = None                 # mydj.vocals.VocalMap
    hooks: list = field(default_factory=list)
    entries: list[tuple[int, str]] = field(default_factory=lambda: [(0, "intro")])
    words: list | None = None                # mydj.words.Word list, if the song was transcribed


def load_context(ta: TrackAnalysis) -> TrackContext:
    from .hooks import entry_points, get_hooks
    from .vocals import get_vocal_map
    from .words import load_words

    vm = get_vocal_map(ta.path, ta)
    from .levels import audible_span, inst_bars
    inst_bars(ta)          # per-bar beat level without the voice, cached now so planning is quick
    audible_span(ta)
    hooks = get_hooks(ta.path, ta, vm.bar_activity)
    try:
        from .genre import features as genre_clues
        genre_clues(ta, vm)    # measured once while the song is learned, so planning only reads the cache
    except Exception:  # noqa: BLE001 - a song without genre clues still mixes
        pass
    return TrackContext(ta, vm, hooks, entry_points(ta, hooks), load_words(ta))


def _crossing_line(vm, t: float, tol: float = 0.15):
    """The vocal line that would be cut at time t, if any (allowing a small tolerance)."""
    for ln in vm.lines:
        if ln.start < t - tol and ln.end > t + tol:
            return ln
    return None


def _a_stop(vm, t: float, beat: float) -> tuple[bool, float | None, float]:
    """Can A's vocal stop for a swap at t? Returns (ok, time A's vocal ends, fade seconds).
    Either no line crosses t, or one of A's phrases ends (a real pause begins) in the two
    beats before t, so A finishes a phrase and the swap lands a moment later."""
    from .vocals import phrase_end_in

    if _crossing_line(vm, t) is None:
        return True, _a_last_end(vm, t), 0.3
    pe = phrase_end_in(vm, t - 2 * beat, t + 0.12)
    if pe is not None:
        return True, pe, 0.06
    return False, None, 0.0


def _b_vox_on(b: TrackAnalysis, vm, t_swap: float) -> float | None:
    """Where B's vocals switch on for a swap at t_swap, or None if B would start mid-phrase.
    Allowed: silence at the swap, a pickup line starting up to 1.5 beats before it, or a
    real phrase start up to 2 beats after it (B's beat has already landed by then)."""
    from .vocals import phrase_start_in

    beat = 60.0 / b.bpm
    ln = _crossing_line(vm, t_swap)
    if ln is None:
        for cand in vm.lines:
            if t_swap - 1.5 * beat <= cand.start <= t_swap + 0.15:
                return min(cand.start, t_swap) - 0.03
        return t_swap - 0.03
    if t_swap - ln.start <= 1.5 * beat:
        return ln.start - 0.03
    ps = phrase_start_in(vm, t_swap - 1.5 * beat, t_swap + 2 * beat)
    if ps is not None:
        return ps - 0.03
    return None


def _a_last_end(vm, t: float) -> float | None:
    ends = [ln.end for ln in vm.lines if ln.end <= t + 0.15]
    return max(ends) if ends else None


def plan_vocal_transition(a: TrackContext, b: TrackContext) -> TransitionPlan:
    """v2: a real blend whenever possible; the older vocal moves stay as fallbacks."""
    glide = plan_glide_blend(a, b)
    if glide is not None:
        return glide
    return plan_vocal_transition_v1(a, b)


def plan_glide_blend(a: TrackContext, b: TrackContext) -> TransitionPlan | None:
    """Both beats play together for 8 to 16 bars while the tempo glides from A's to B's.

    Vocals: A keeps its voice until one of its phrases ends inside the blend, then B's
    voice waits for its own next phrase start. Each voice is heard where its song is
    barely stretched (A early in the glide, B late), so big tempo gaps stay musical."""
    from .vocals import phrase_end_in, phrase_start_in

    ta, tb = a.ta, b.ta
    if a.vm is None or b.vm is None or ta.n_bars < 16 or tb.n_bars < 16:
        return None
    ratio, gap = tempo_relation(ta, tb)
    if gap > MAX_GLIDE:
        return None
    kd = camelot_distance(ta.camelot, tb.camelot)
    nA = ta.n_bars
    a_bounds = set(_section_starts(ta)) | {nA}
    hooks = [e for e, lab in b.entries if lab == "hook" and e <= tb.n_bars * 0.5]
    best: TransitionPlan | None = None
    for L in (16, 8):
        nb = int(round(L / ratio))                      # B bars covered by the blend
        b_starts = {0} | {h - nb for h in hooks if h - nb >= 0}
        for a0 in range(max(int(nA * 0.5), 0), nA - L + 1):
            a1 = a0 + L
            if a0 % 4 and a0 not in a_bounds:
                continue
            ta0, ta1 = ta.downbeats[a0], ta.downbeats[a1]
            span = ta1 - ta0
            # Mashup moment: if A is rapping here, its beat drops out early and its vocal
            # rides over B's beat and melody, ending on a phrase end late in the blend.
            acap = float(np.mean(a.vm.bar_activity[a0:a1])) >= 0.5
            lo, hi = (0.45, 0.92) if acap else (0.2, 0.85)
            if not any(ln.start < ta0 + hi * span and ln.end > ta0 + lo * span for ln in a.vm.lines):
                a_off, clean_a = _a_last_end(a.vm, ta0 + lo * span), True   # no vocals in that stretch
                acap = False
            else:
                a_off = phrase_end_in(a.vm, ta0 + lo * span, ta0 + hi * span)
                clean_a = a_off is not None
                if a_off is None:
                    a_off = ta0 + 0.6 * span                                   # fallback: fade over a beat
                    acap = False
            for b0 in sorted(b_starts):
                if b0 + nb >= len(tb.downbeats):
                    continue
                tb0, tb1 = tb.downbeats[b0], tb.downbeats[b0 + nb]
                frac = max(0.0, min(1.0, ((a_off if a_off is not None else ta0) - ta0) / span))
                tb_equiv = tb0 + frac * (tb1 - tb0) + 0.2
                b_on = phrase_start_in(b.vm, tb_equiv, tb_equiv + 30.0)
                if _crossing_line(b.vm, tb_equiv) is None:
                    # B is silent at the handoff point: its next line start is fine too.
                    nxt = [ln.start for ln in b.vm.lines if ln.start >= tb_equiv]
                    if nxt and (b_on is None or nxt[0] < b_on):
                        b_on = nxt[0]
                why, sc = [], 0.0
                if a1 in a_bounds:
                    sc += 3.0
                    why.append(f"blend ends on A's section line at bar {a1}")
                if b0 > 0:
                    sc += 3.0
                    why.append(f"B's hook lands as the blend ends (B bar {b0 + nb})")
                if clean_a:
                    sc += 3.0
                    why.append("A's vocal stops at the end of a phrase")
                if acap:
                    sc += 3.0
                    ride = (a_off - ta0) / span * L
                    why.append(f"mashup: A's vocal rides over B's beat and melody for about {ride:.0f} bars")
                else:
                    sc -= 8.0
                    why.append("A's vocal fades mid-phrase (no phrase end in the blend)")
                wait = (b_on - tb1) if b_on is not None else 30.0
                if wait > 8.0:
                    sc -= 2.0
                sc -= 0.15 * (nA - a1)
                sc -= 0.08 * b0
                sc -= 15.0 * gap
                if gap > 0.06 and L == 8:
                    sc -= 1.0   # big tempo gaps need the longer glide
                if kd >= 3:
                    sc -= 0.15 * L
                ae = np.asarray(ta.bar_energy_db[a0:a1])
                bi = np.clip(b0 + (np.arange(L) / ratio).astype(int), 0, len(tb.bar_energy_db) - 1)
                be = np.asarray(tb.bar_energy_db)[bi]
                combined = 10 * np.log10(10 ** (ae / 10) + 10 ** (be / 10))
                sc -= 0.6 * float(np.sum(np.maximum(0.0, -8.0 - combined)))
                if best is None or sc > best.score:
                    best = TransitionPlan(
                        "glide_blend", a0, b0, L, ratio, round(gap * 100, 2), kd, round(sc, 2), why,
                        entry_label="hook" if b0 > 0 else "intro", acapella=acap,
                        a_vox_end=a_off, b_vox_on=(b_on - 0.03) if b_on is not None else None,
                        a_vox_fade=0.3 if clean_a else 60.0 / ta.bpm)
    if best is not None:
        best.reasons += [
            f"{best.length_bars}-bar blend, tempo glides {ta.bpm:.1f} -> {tb.bpm:.1f} BPM"
            + (" (half/double time)" if ratio != 1.0 else ""),
            f"keys {ta.camelot_str} -> {tb.camelot_str}, Camelot distance {kd}",
        ]
    return best


def plan_vocal_transition_v1(a: TrackContext, b: TrackContext) -> TransitionPlan:
    ta, tb = a.ta, b.ta
    if a.vm is None or b.vm is None:
        return plan_transition(ta, tb)
    ratio, stretch = tempo_relation(ta, tb)
    kd = camelot_distance(ta.camelot, tb.camelot)
    if stretch > MAX_VOCAL_STRETCH or ta.n_bars < 16 or tb.n_bars < 8:
        return _vocal_echo_out(a, b, ratio, stretch, kd)

    a_bounds = set(_section_starts(ta)) | {ta.n_bars}
    nA = ta.n_bars
    a_bar = np.median(np.diff(ta.downbeats))
    b_bar = np.median(np.diff(tb.downbeats))
    scale = a_bar / b_bar * ratio  # B seconds to global seconds while B is locked to A

    # B swap points: hooks and verses from the hook finder, plus "end of the intro".
    b_swaps: list[tuple[int, str]] = [(e, lab) for e, lab in b.entries if e >= 2]
    first_vocal = next((ln.start for ln in b.vm.lines), None)
    if first_vocal is not None:
        fb = int(np.searchsorted(tb.downbeats, first_vocal + 0.2)) - 1
        for e in (4, 8, 16):
            if e <= max(fb, 0) + 1:
                b_swaps.append((e, "intro"))
    # Enter B early enough that most of it still gets played.
    b_swaps = sorted({(e, lab) for e, lab in b_swaps if e <= tb.n_bars * 0.5})

    best: TransitionPlan | None = None
    for S_A in range(max(int(nA * 0.55), 4), nA + 1):
        on_line = S_A in a_bounds
        if not on_line and S_A % 4:
            continue
        tA = ta.downbeats[S_A] if S_A < len(ta.downbeats) else ta.downbeats[-1]
        ok, a_end, a_fade = _a_stop(a.vm, tA, 60.0 / ta.bpm)
        if not ok:
            continue  # A would be cut mid-line
        for S_B, label in b_swaps:
            if S_B >= len(tb.downbeats):
                continue
            tB = tb.downbeats[S_B]
            von = _b_vox_on(tb, b.vm, tB)
            if von is None:
                continue  # B would come in mid-line
            # Handoff: A's last line must be over before B's first word (in global time).
            lead = (tB - von) * scale            # how long before the swap B's vocal starts
            if a_end is not None and (tA - a_end) < lead + 0.05:
                continue
            gap = None if a_end is None else (tA - a_end) - lead
            for L in (2, 4, 8, 16):
                a0, b0 = S_A - L, S_B - int(round(L / ratio))
                if a0 < 0 or b0 < 0:
                    continue
                why: list[str] = []
                sc = 0.0
                if on_line:
                    sc += 3.0
                    why.append(f"swap on A's section line at bar {S_A}")
                sc += ENTRY_BONUS.get(label, 0.0)
                why.append(f"B comes in at its {label} (bar {S_B})")
                a_voc = float(np.mean(a.vm.bar_activity[a0:S_A])) if S_A > a0 else 0.0
                acap = a_voc >= 0.4
                if gap is not None and gap <= 2.0:
                    sc += 3.0
                    why.append(f"vocal handoff: A's line ends {gap:.1f}s before B's first word")
                elif gap is not None and gap <= 6.0:
                    sc += 1.0
                elif gap is not None:
                    sc -= 1.0
                elif acap:
                    sc += 1.0
                sc -= 0.15 * (nA - S_A)          # do not throw away much of A
                sc -= 0.1 * b0                   # skipped part of B
                sc -= 20 * stretch
                sc += LENGTH_BONUS[L]
                if kd >= 3:
                    sc -= (0.05 if acap else 0.25) * L
                # Dead air: A fading out over a quiet part of B.
                ae = np.asarray(ta.bar_energy_db[a0:S_A])
                bi = np.clip(b0 + (np.arange(L) / ratio).astype(int), 0, len(tb.bar_energy_db) - 1)
                be = np.asarray(tb.bar_energy_db)[bi]
                combined = 10 * np.log10(10 ** (ae / 10) + 10 ** (be / 10))
                sc -= 0.6 * float(np.sum(np.maximum(0.0, -8.0 - combined)))
                if acap:
                    why.append("A's vocal rides over B's beat (A's instrumental drops out)")
                if best is None or sc > best.score:
                    best = TransitionPlan(
                        "beat_under", a0, b0, L, ratio, round(stretch * 100, 2), kd, round(sc, 2), why,
                        entry_label=label, acapella=acap, a_vox_end=a_end, b_vox_on=von, a_vox_fade=a_fade)

    # A long vocal-free intro and outro can still take a classic long blend.
    legacy = plan_transition(ta, tb)
    if legacy.technique in ("blend", "drop_swap"):
        from .vocals import vocal_free

        s, L = legacy.a_start_bar, legacy.length_bars
        if (vocal_free(a.vm, ta.downbeats[s], ta.downbeats[min(s + L, nA)])
                and vocal_free(b.vm, tb.downbeats[0], tb.downbeats[min(L, tb.n_bars)])):
            legacy.reasons.append("no vocals in either track during the overlap")
            if best is None or legacy.score > best.score:
                best = legacy

    if best is None:
        return _vocal_echo_out(a, b, ratio, stretch, kd)
    best.reasons += [
        f"tempo {ta.bpm:.1f} -> {tb.bpm:.1f} BPM, B stretched {best.stretch_pct:.1f}%"
        + (" (half/double time)" if ratio != 1.0 else ""),
        f"keys {ta.camelot_str} -> {tb.camelot_str}, Camelot distance {kd}",
    ]
    return best


def _vocal_echo_out(a: TrackContext, b: TrackContext, ratio: float, stretch: float, kd: int) -> TransitionPlan:
    ta, tb = a.ta, b.ta
    nA = ta.n_bars
    a_bounds = set(_section_starts(ta))
    beat = 60.0 / ta.bpm
    best_s, best_sc = None, -1e9
    for s in range(max(int(nA * 0.55), 4), max(nA - 1, 5)):
        t = ta.downbeats[s]
        if a.vm is not None and not _a_stop(a.vm, t, beat)[0]:
            continue
        sc = (3.0 if s in a_bounds else 0.0) - 0.15 * (nA - s)
        end = _a_last_end(a.vm, t) if a.vm else None
        if end is not None and t - end <= 4 * beat:
            sc += 2.0  # the echo repeats the end of a line
        if sc > best_sc:
            best_s, best_sc = s, sc
    s = best_s if best_s is not None else max(4, nA - 8)
    a_end, a_fade = None, 0.3
    if a.vm is not None:
        ok, end, fade = _a_stop(a.vm, ta.downbeats[s], beat)
        if ok and fade < 0.3:
            a_end, a_fade = end, fade

    # B drops at its hook if its intro is long, otherwise from the top.
    entry, label = 0, "intro"
    hooks = [e for e, lab in b.entries if lab == "hook" and e <= tb.n_bars * 0.45]
    first_vocal = next((ln.start for ln in b.vm.lines), None) if b.vm else None
    long_intro = first_vocal is not None and first_vocal > 8 * 60.0 / tb.bpm * 4
    if hooks and long_intro:
        entry, label = hooks[0], "hook"
    von = None
    if b.vm and entry > 0:
        von = _b_vox_on(tb, b.vm, tb.downbeats[entry])
        if von is None:
            entry, label = 0, "intro"
    if entry == 0:
        # After a cut there is nothing under B, so B must arrive with energy: skip a quiet
        # build-up and come in on the first loud phrase line instead.
        for e in (0, 4, 8):
            if e + 2 > tb.n_bars:
                break
            loud = float(np.mean(tb.bar_energy_db[e:e + 2])) >= -8.0
            v = _b_vox_on(tb, b.vm, tb.downbeats[e]) if (b.vm and e > 0) else None
            if loud and (e == 0 or not b.vm or v is not None):
                entry, von = e, v
                if e > 0:
                    label = "intro"
                break
    why = [
        f"tempos too far apart to beatmatch vocals ({ta.bpm:.1f} vs {tb.bpm:.1f} BPM, {stretch * 100:.1f}% stretch)"
        if stretch > MAX_VOCAL_STRETCH else "no clean vocal handoff found",
        f"A echoes out at bar {s}" + (" on the end of a line" if best_sc >= 2 else ""),
        f"B drops in at its {label} (bar {entry})",
    ]
    return TransitionPlan("echo_out", s, entry, 0, ratio, 0.0, kd, round(best_sc, 2), why,
                          entry_label=label, b_vox_on=von, a_vox_end=a_end, a_vox_fade=a_fade)
