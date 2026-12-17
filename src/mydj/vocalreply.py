"""Fit a short line from the next vocalist into a pause between two sung lines."""
from __future__ import annotations

import math

import numpy as np

from .words import best_match, words_in


def _lines(ctx):
    """Keep the original beat phase and leave room for the consonants at either end."""
    t, vm = ctx.ta, ctx.vm
    for i, line in enumerate(vm.lines):
        j = int(np.searchsorted(t.downbeats, line.start, side="right")) - 1
        if not 0 <= j < min(t.n_bars, len(vm.bar_activity)) or vm.bar_activity[j] < 0.3:
            continue
        beat = (t.downbeats[j + 1] - t.downbeats[j]) / 4
        if not 0.75 * beat <= line.end - line.start <= 3.8 * beat:
            continue
        start, end = line.start - 0.055, line.end + 0.075
        if start < 0 or end > t.duration or (i and vm.lines[i - 1].end > start - 0.03):
            continue
        if i + 1 < len(vm.lines) and vm.lines[i + 1].start < end + 0.03:
            continue
        phase = (line.start - t.downbeats[j]) / beat
        hook = any(h.start_bar <= j < h.end_bar for h in ctx.hooks)
        yield start, end, beat, phase, hook, words_in(ctx.words, start, end)


def place(A, B, ca, cb, plan, switch):
    from .levels import inst_bars, quiet
    from .render import Loop

    if not B.use_stems or plan.extra.get("fit") == "poor" or plan.extra.get("key_rel") == "clash":
        return False
    a = ca.ta
    levels = inst_bars(a)
    if levels is None:
        return False
    answers = list(_lines(cb))
    best = None
    for call, back in zip(ca.vm.lines, ca.vm.lines[1:]):
        if back.start - call.end < 0.6:
            continue
        left, right = float(A.to_global(call.end)), float(A.to_global(back.start))
        if left < max(A.g_start + 10, switch - 32) or right > switch - 5:
            continue
        k = int(np.searchsorted(a.downbeats, call.end, side="right")) - 1
        if not 0 <= k < a.n_bars:
            continue
        grid = float(A.to_global(a.downbeats[k]))
        beat = (float(A.to_global(a.downbeats[k + 1])) - grid) / 4
        if beat <= 0 or right - left > 8 * beat:
            continue
        words = words_in(ca.words, max(call.start, call.end - 1.5), call.end)
        for src, end, unit, phase, hook, lyrics in answers:
            ratio = beat / unit
            if not 0.94 <= ratio <= 1.06:
                continue
            at = grid + (phase % 1) * beat - 0.055 * ratio
            at += math.ceil((left + 0.12 - at) / beat) * beat
            finish = at + (end - src) * ratio
            if finish > right - 0.12 or finish > B.g_start - 0.2:
                continue
            if any(x.start < finish and x.end > at for x in (*A.loops, *A.platters, *B.loops, *B.platters)):
                continue
            s, e = map(float, A.to_track([at, finish]))
            lo, hi = np.searchsorted(a.downbeats, [s, e], side="right") - 1
            if quiet(levels, range(lo, hi + 1), -10):
                continue
            u, v = np.searchsorted(a.beats, [s, e], side="left")
            active = ca.vm.beat_activity[u:v]
            if not len(active) or max(active) > 0.25:
                continue
            match, wa, wb, kind = best_match(words, lyrics[:2])
            if match < 0.45 or min(wa.prob, wb.prob) < 0.6:
                match, kind = 0, ""
            score = 3 * match + hook + (finish - at) / (right - left) - abs(1 - ratio)
            if best is None or score > best[0]:
                best = (score, at, finish, src, end, kind)
    if best is None:
        return False
    _, at, finish, src, end, kind = best
    length = finish - at
    B.loops.append(Loop(src, end, "vox", at, [length], length, hp=[(at, 0.25)]))
    plan.extra.update(tease=[at, finish], vocal_reply=True)
    why = "Call and response: the next singer answers in a gap before the first singer returns"
    if kind:
        plan.extra["word_match"] = kind
        why += f" ({kind})"
    plan.reasons.append(why)
    return True
