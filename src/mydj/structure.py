"""Song structure: which part of the song every bar belongs to.

A DJ knows where the intro ends, where the verses and choruses are, where the build-up and
the breakdown sit and where the outro starts. MyDJ used to know section edges and hooks but
not what each section was, so it could loop the fading tail of an outro, loop a single boom
hit, or hand over from the very end of a song. This module names every bar:

  intro      before the song's body: often thin, often long (skipped in upbeat sets)
  verse      a sung or rapped stretch that is not the hook
  pre        a short build right before a chorus or drop (energy rising)
  chorus     the hook: the repeated material, sung
  drop       the hook of an instrumental song (EDM, house): repeated, loud, little voice
  breakdown  a stretch inside the body where the bass or the beat drops away
  bridge     a stretch after the first chorus that is neither verse nor chorus
  outro      after the last loud or sung part

It also finds the phrase grid (the 8-bar lines a DJ counts) and which bars are safe to loop:
inside a stable full-energy section, with a real beat (not one hit and silence), not in a fade.

Everything comes from data the engine already has (bar energy, bass, beat level without the
voice, vocal activity, hooks), so it costs nothing to compute and needs no extra model.
Research basis: phrase mixing guides (Native Instruments, DJ.Studio phrase detection, Digital DJ
Tips), and structure analysis by self-similarity and novelty (Foote; Serra et al. structural
features), which hooks.py and analysis.py already implement.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

STRUCTURE_VERSION = 1
BODY_LABELS = ("verse", "pre", "chorus", "drop", "breakdown", "bridge")
LOOP_LABELS = ("verse", "chorus", "drop", "bridge")
LONG_INTRO_S = 20.0          # an intro longer than this is skipped in normal and hype sets


@dataclass
class Structure:
    labels: list[str]        # one per bar
    phase: int               # 8-bar phrases start on bars where (bar - phase) % 8 == 0
    body_start: int          # first bar of the body (the intro ends here)
    outro_start: int         # first bar of the outro
    music_end: int           # last bar with music in it
    loopable: list[bool]     # bar is safe to loop as a beat or a line
    fading: list[bool]       # bar is inside a fade out or the closing tail
    intro_s: float           # length of the intro in seconds

    def label(self, bar: int) -> str:
        if not self.labels:
            return "verse"
        return self.labels[int(np.clip(bar, 0, len(self.labels) - 1))]

    def phrase_pos(self, bar: int) -> int:
        """Where a bar sits in its 8-bar phrase (0 = the phrase's first bar)."""
        return (int(bar) - self.phase) % 8

    def on_phrase(self, bar: int, size: int = 8) -> bool:
        return (int(bar) - self.phase) % size == 0

    def starts_section(self, bar: int) -> bool:
        b = int(bar)
        return 0 < b < len(self.labels) and self.labels[b] != self.labels[b - 1]

    def ends_section(self, bar: int) -> bool:
        """True when bar is the first bar after a section (A can leave on it)."""
        return self.starts_section(bar) or int(bar) == self.outro_start

    def can_loop(self, bar: int) -> bool:
        return 0 <= int(bar) < len(self.loopable) and self.loopable[int(bar)]

    def summary(self) -> str:
        """Compact run-length view, e.g. 'intro 0-8, verse 8-24, chorus 24-32, ...'."""
        out, i = [], 0
        while i < len(self.labels):
            j = i
            while j < len(self.labels) and self.labels[j] == self.labels[i]:
                j += 1
            out.append(f"{self.labels[i]} {i}-{j}")
            i = j
        return ", ".join(out)


_memo: dict[str, Structure] = {}


def _pad(v, n: int, fill: float) -> np.ndarray:
    a = np.asarray(v if v is not None else [], float)[:n]
    return np.pad(a, (0, n - len(a)), constant_values=fill) if len(a) < n else a


def _snap(bar: int, phase: int, lo: int, hi: int, reach: int = 2) -> int:
    """Move a bar to the nearest 4-bar line of the phrase grid when one is within reach."""
    best = bar
    for d in range(0, reach + 1):
        for c in (bar - d, bar + d):
            if lo <= c <= hi and (c - phase) % 4 == 0:
                return c
    return best


def _phase(marks: list[int], n: int) -> int:
    """The phrase offset (0..7) that puts the most section edges on 8-bar (or 4-bar) lines."""
    if not marks:
        return 0
    best, best_sc = 0, -1.0
    for p in range(8):
        sc = sum(1.0 if (m - p) % 8 == 0 else 0.4 if (m - p) % 4 == 0 else 0.0 for m in marks)
        sc += 0.3 if p == 0 else 0.0          # most songs count from their first bar
        if sc > best_sc:
            best, best_sc = p, sc
    return best


def analyse(ctx) -> Structure:
    """Structure of a song from its TrackContext (analysis, vocal map, hooks)."""
    ta, vm = ctx.ta, ctx.vm
    key = ta.fingerprint
    if key in _memo:
        return _memo[key]
    n = ta.n_bars
    if n < 4:
        st = Structure(["verse"] * n, 0, 0, n, max(0, n - 1), [False] * n, [False] * n, 0.0)
        _memo[key] = st
        return st
    from .analysis import smooth
    from .levels import audible_span, inst_bars, inst_floor

    E = _pad(ta.bar_energy_db, n, -60.0)
    Bs = _pad(ta.bar_bass_db, n, -60.0)
    I = inst_bars(ta)
    I = _pad(I, n, -60.0) if I is not None else E.copy()
    F = inst_floor(ta)
    F = _pad(F, n, -60.0) if F is not None else I - 8.0
    V = _pad(vm.bar_activity if vm is not None else None, n, 0.0)
    Es = smooth(E, 1.0)
    db = np.asarray(ta.downbeats, float)
    bar_s = float(np.median(np.diff(db))) if len(db) > 1 else 2.0

    # Where the music really ends (silence or a long fade after it has bar lines too).
    heard_to = audible_span(ta)[1]
    music_end = int(np.clip(np.searchsorted(db, heard_to) - 1, 0, n - 1))

    full = (Es >= -6.0) & (I >= -11.0)
    sung = V >= 0.4

    # Hooks: the repeated, hook-like material (chorus or drop).
    hook = np.zeros(n, bool)
    marks: list[int] = []
    hooks = list(getattr(ctx, "hooks", []) or [])
    top = max((h.score for h in hooks), default=0.0)
    for h in hooks:
        L = max(1, h.end_bar - h.start_bar)
        for h0 in (h.start_bar, *h.repeats):
            if 0 <= h0 < n:
                if h.score >= 0.9 * top:       # the chorus; the other repeats are verses that come back
                    hook[h0:min(n, h0 + L)] = True
                marks += [h0, min(n, h0 + L)]
    sec = [sg.start_bar for sg in getattr(ta, "sections", []) if 0 < sg.start_bar < n]
    marks += sec

    # Body: from the first run of full bars (3 of 4) or the first sung bars, to the last loud or sung bar.
    body_start = 0
    for b in range(0, max(1, n - 3)):
        if full[b:b + 4].sum() >= 3 or (sung[b:b + 2].all() and Es[b] >= -9.0):
            body_start = b
            break
    last = 0
    for b in range(min(n, music_end + 1) - 1, -1, -1):
        if (full[b] and (b == 0 or full[b - 1])) or (sung[b] and Es[b] >= -12.0):
            last = b
            break
    phase = _phase(marks + [body_start], n)
    body_start = _snap(body_start, phase, 0, max(0, n - 1)) if body_start > 0 else 0
    if body_start > 0 and full[:body_start].sum() >= 0.75 * body_start and not sung[:body_start].any():
        pass  # a loud instrumental intro is still an intro (a DJ-friendly club intro)
    outro_start = int(min(n, max(body_start + 4, last + 1)))
    outro_start = _snap(outro_start, phase, body_start + 4, min(n, music_end + 1))

    labels = ["verse"] * n
    for b in range(0, body_start):
        labels[b] = "intro"
    for b in range(outro_start, n):
        labels[b] = "outro"

    # Segments of the body: section edges and hook edges, at least 2 bars long.
    edges = sorted({body_start, outro_start, *[m for m in marks if body_start < m < outro_start]})
    segs = []
    for a, b in zip(edges[:-1], edges[1:]):
        if b - a >= 2 or not segs:
            segs.append([a, b])
        else:
            segs[-1][1] = b
    # Long stretches are judged phrase by phrase (8 bars on the grid), so one long section edge
    # does not turn half the song into a single chorus.
    split = []
    for a, b in segs:
        cuts = [a] + [x for x in range(a + 1, b) if (x - phase) % 8 == 0 and x - a >= 4 and b - x >= 4] + [b]
        split += [[u, v] for u, v in zip(cuts[:-1], cuts[1:])]
    segs = split
    body_E = float(np.median(Es[body_start:outro_start])) if outro_start > body_start else 0.0
    first_hook = None
    seg_lab = []
    for a, b in segs:
        h = float(np.mean(hook[a:b]))
        v = float(np.mean(V[a:b]))
        e = float(np.mean(Es[a:b]))
        bass = float(np.mean(Bs[a:b]))
        inst = float(np.mean(I[a:b]))
        if h >= 0.5 and e >= body_E - 2.0:
            lab = "chorus" if v >= 0.3 else "drop"
        elif bass < -10.0 or inst < -12.0 or e < body_E - 6.0:
            lab = "breakdown"
        elif v >= 0.35:
            lab = "verse"
        else:
            lab = "bridge" if first_hook is not None else "verse"
        if lab in ("chorus", "drop") and first_hook is None:
            first_hook = a
        seg_lab.append(lab)
    # A short rise right before a chorus or drop is its build (pre-chorus).
    for k in range(len(segs) - 1):
        a, b = segs[k]
        if seg_lab[k] in ("verse", "bridge", "breakdown") and seg_lab[k + 1] in ("chorus", "drop") and b - a <= 8:
            half = max(1, (b - a) // 2)
            if float(np.mean(Es[a + half:b])) >= float(np.mean(Es[a:a + half])) + 1.0 or b - a <= 4:
                seg_lab[k] = "pre"
    # No hooks found at all: the loudest sung quarter of the body is the chorus.
    if first_hook is None and segs:
        es = np.array([float(np.mean(Es[a:b])) for a, b in segs])
        top = np.percentile(es, 75)
        for k, (a, b) in enumerate(segs):
            if es[k] >= top and seg_lab[k] in ("verse", "bridge"):
                seg_lab[k] = "chorus" if float(np.mean(V[a:b])) >= 0.3 else "drop"
    # Whatever comes before the first verse, chorus or drop and is thinner (a breakdown, a build,
    # an instrumental stretch) is the intro: a DJ counts the song from where it really starts.
    for k, lab in enumerate(seg_lab):
        if lab in ("verse", "chorus", "drop"):
            break
        seg_lab[k] = "intro"
    for (a, b), lab in zip(segs, seg_lab):
        for x in range(a, b):
            labels[x] = lab
    if seg_lab and seg_lab[0] == "intro":
        k = 0
        while k < len(seg_lab) and seg_lab[k] == "intro":
            k += 1
        body_start = segs[k][0] if k < len(segs) else outro_start

    # Fades: the outro once it falls 3 dB under the body, anything after the music ends, and a
    # falling run of 3+ bars that loses 6 dB anywhere in the last quarter.
    fading = [False] * n
    ref = float(Es[max(0, outro_start - 1)]) if outro_start > 0 else 0.0
    for b in range(outro_start, n):
        if b > music_end or Es[b] < ref - 3.0 or Es[b] < body_E - 4.0:
            fading[b] = True
    for b in range(int(0.75 * n), n - 2):
        if E[b] - E[b + 2] >= 6.0 and E[b + 1] < E[b] and E[b + 2] < E[b + 1]:
            for x in range(b + 1, n):
                if E[x] > E[b] - 2.0:
                    break
                fading[x] = True

    # Loopable: a stable bar in a full section, with a real beat in every half beat.
    loopable = [False] * n
    for b in range(1, n):
        if labels[b] not in LOOP_LABELS or fading[b] or b > music_end:
            continue
        if E[b] < -7.5 or I[b] < -11.0 or F[b] < -20.0:
            continue
        if F[b] < I[b] - 15.0:
            continue                     # one hit and then nothing: a boom, not a groove
        if abs(E[b] - E[b - 1]) > 4.0:
            continue                     # the bar where something changes is not a loop
        loopable[b] = True

    st = Structure(labels, phase, body_start, outro_start, music_end, loopable, fading,
                   float(db[min(body_start, len(db) - 1)] - db[0]) if body_start else 0.0)
    if hooks:
        _memo[key] = st        # a context without its hooks (a bare one) is not remembered
    return st


def reset() -> None:
    _memo.clear()


MID_PHRASE_EXIT = 3.0     # DJs leave on a 4 or 8 bar line; off it costs this much


def exit_quality(st: Structure, s: int) -> tuple[float, str]:
    """How good bar s is as the bar where A hands over (score, reason). A DJ leaves at the end of
    a phrase, after a chorus or a verse, before the outro winds down; never from inside a fade."""
    lab_before = st.label(s - 1)
    sc, why = 0.0, ""
    if st.fading[min(s - 1, len(st.fading) - 1)] if st.fading else False:
        return -12.0, "A would leave from inside its fade-out"
    if s - 1 > st.music_end:
        return -14.0, "A's music has already ended there"
    if st.ends_section(s) and st.on_phrase(s, 4):
        sc += 1.5
        why = f"A's {lab_before} ends on this bar"
    if st.on_phrase(s):
        sc += 1.0
    elif st.on_phrase(s, 4):
        sc += 0.5
    else:
        sc -= MID_PHRASE_EXIT
        why = "A would leave in the middle of a phrase"
    if lab_before == "pre":
        sc -= 2.0
        why = "A would leave right in its build, before the payoff"
    if lab_before == "outro" and s - st.outro_start > 8:
        sc -= 1.5
        why = "A is deep into its outro"
    return sc, why


def entry_quality(st: Structure, d: int, mood: str) -> tuple[float, str]:
    """How good bar d is as the bar where B lands (score, reason)."""
    lab = st.label(d)
    sc, why = 0.0, ""
    if lab in ("chorus", "drop"):
        sc += 1.0 if mood != "chill" else 0.3
        why = f"B lands on its {lab}"
    elif lab == "verse" and st.starts_section(d):
        sc += 0.6
        why = "B lands on the start of a verse"
    elif lab == "outro" or (st.fading and st.fading[min(d, len(st.fading) - 1)]):
        return -10.0, "B would land in its own outro"
    elif lab == "breakdown":
        sc -= 1.0
        why = "B would land in a breakdown"
    elif lab == "pre":
        sc -= 0.5
    if st.on_phrase(d):
        sc += 0.8
    elif not st.on_phrase(d, 4):
        sc -= 1.5
        why = why or "B would land in the middle of a phrase"
    if lab == "intro" and mood != "chill" and st.intro_s > LONG_INTRO_S:
        sc -= 1.5
        why = "B's long intro would play"
    return sc, why
