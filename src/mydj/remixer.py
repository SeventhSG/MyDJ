"""Remix (beta): one new track out of two songs, the voice of one over the beat of the other.

What a remix is made of:
  the voice song   its verse, the lines before its hook, and the hook, taken from the vocal stem
  the beat song    its instrumental: a groove for the verse, its loudest part for the hook, and, in
                   the long version, its own hook with its own singer, so both songs are heard

Both are laid beat by beat on one steady grid at the beat song's tempo, so neither drifts. The voice
is moved up or down by at most MAX_SHIFT semitones when the keys would clash. Blocks start on bar
lines; the voice is only let in and out between words where there is a gap.

`pairs` ranks songs by how well they would do this, from what MyDJ already learned about them.
Finished remixes wait in remixes/ inside MyDJ's folder until they are saved as a file or dropped.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 44100
MAX_SHIFT = 3              # semitones a voice may move; further sounds like a toy
MAX_STRETCH = 0.16         # tempo gap no remix is made across
SPLIT_FROM = 0.06          # above this stretch the beat meets the voice part of the way
SPLIT_MOST = 0.04
MIN_LINES = 0.35           # share of a hook that must be sung
LUFS = -12.0
KEEP = 12                  # unsaved remixes kept
SPARE = 512 << 20          # disk space left free
FORMATS = {".mp3": ["-c:a", "libmp3lame", "-b:a", "320k"], ".m4a": ["-c:a", "aac", "-b:a", "256k"],
           ".flac": ["-c:a", "flac"], ".wav": ["-c:a", "pcm_s16le"]}
PAIR_SONGS = 300           # songs looked at in one search for pairs
_ID = re.compile(r"^[0-9a-f]{32}$")

_job_lock = threading.Lock()
_job: dict | None = None


class Cancelled(RuntimeError):
    pass


# --------------------------------------------------------------------------- which songs fit

@dataclass
class Fit:
    voice: int               # index of the song that sings
    beat: int
    score: float             # 0..100
    stretch: float           # how much the voice's tempo changes (0.03 = 3%)
    k: float                 # grid beats per beat of the voice song (2 = it counts half as fast)
    shift: int               # semitones the voice moves
    key: str                 # key relation after the shift
    why: list[str]


_KEY_COST = {"same": 0.0, "relative": 0.05, "adjacent": 0.12, "unknown": 0.35, "boost": 0.4, "diagonal": 0.45,
             "clash": 1.0}


def _key_fit(tv, tb) -> tuple[int, str, float]:
    """(semitones, relation, cost 0..1) of the smallest move that makes the voice sit in the beat's key."""
    from .compat import KEY_CONF_MIN, key_relation
    from .keys import camelot

    if min(tv.key_confidence, tb.key_confidence) < KEY_CONF_MIN:
        return 0, "unknown", _KEY_COST["unknown"]

    class Moved:
        key_confidence = 1.0

        def __init__(self, s):
            self.camelot = camelot((tv.key_pc + s) % 12, tv.key_mode)

    best = (9.0, 0, "clash")
    for s in sorted(range(-MAX_SHIFT, MAX_SHIFT + 1), key=abs):
        rel, _ = key_relation(tb, Moved(s))
        cost = _KEY_COST[rel] + 0.07 * abs(s)
        if cost < best[0] - 1e-9:
            best = (cost, s, rel)
    return best[1], best[2], min(1.0, best[0])


def _sung(c, b0: int, n: int) -> float:
    act = np.asarray(c.vm.bar_activity[b0:b0 + n] if c.vm else [], float)
    return float(act.mean()) if len(act) >= n else 0.0


def _hook(c) -> tuple[int, int, float]:
    """(start bar, bars, share sung) of the part people sing along to; (-1, 0, 0) without one."""
    best = (-1, 0, 0.0)
    top = -9.0
    for h in c.hooks:
        for b in (h.start_bar, *h.repeats):
            for n in (16, 8):
                if b + n > c.ta.n_bars or n > h.end_bar - h.start_bar:
                    continue
                sung = _sung(c, b, n)
                sc = h.score + 1.2 * sung + (0.1 if n == 16 else 0.0) - 0.15 * _cut_lines(c, b, n)
                if sung >= MIN_LINES and sc > top:
                    top, best = sc, (int(b), n, sung)
    if best[0] < 0 and c.vm:                 # no repeated part found: the loudest sung eight bars
        for b in range(0, c.ta.n_bars - 8, 4):
            sung = _sung(c, b, 8)
            sc = sung + float(np.mean(c.ta.bar_energy_db[b:b + 8])) / 12
            if sung >= 0.5 and sc > top:
                top, best = sc, (b, 8, sung)
    return best


def _cut_lines(c, b: int, n: int) -> int:
    """How many ends of this block fall in the middle of a line that began more than a beat earlier."""
    db = c.ta.downbeats
    beat = 60.0 / c.ta.bpm
    return sum(any(ln.start < t - beat and ln.end > t + beat for ln in c.vm.lines)
               for t in (db[b], db[min(b + n, len(db) - 1)]))


def _beat_level(c) -> np.ndarray:
    """Level of every bar without the voice, in dB under the song's loudest bar."""
    from .levels import inst_bars

    lv = inst_bars(c.ta)
    return np.asarray(lv if lv is not None else c.ta.bar_energy_db, float)[:c.ta.n_bars]


def _drop(c, n: int = 16) -> tuple[int, float]:
    """(start bar, level) of the strongest stretch of beat, on a section or hook line if possible."""
    lv = _beat_level(c)
    if len(lv) < n:
        return 0, -60.0
    marks = {s.start_bar for s in c.ta.sections} | {b for h in c.hooks for b in (h.start_bar, *h.repeats)}
    best, top = 0, -99.0
    for b in range(0, len(lv) - n + 1):
        on = b in marks
        if not on and b % 4:
            continue
        seg = lv[b:b + n]
        sc = float(seg.mean()) + 0.5 * float(seg.min()) + (2.0 if on else 0.0)
        if sc > top:
            best, top = b, sc
    return best, float(lv[best:best + n].mean())


def fit(cs, i: int, j: int, genres=("", "")) -> Fit | None:
    """How well song i's voice would sit on song j's beat; None when it cannot be done."""
    from .compat import tempo_gap
    from .genre import genre_gap

    v, b = cs[i], cs[j]
    gap, k = tempo_gap(b.ta.bpm, v.ta.bpm)
    if gap > MAX_STRETCH or v.vm is None or b.ta.n_bars < 24 or v.ta.n_bars < 24:
        return None
    _, _, sung = _hook(v)
    if not sung:
        return None
    _, lvl = _drop(b)
    shift, rel, key_cost = _key_fit(v.ta, b.ta)
    tempo = float(np.clip(1.0 - gap / 0.13, 0, 1))
    beat = float(np.clip(1.0 + (lvl + 4.0) / 10.0, 0, 1))
    steady = float(np.clip(1.15 - 6.0 * max(v.ta.beat_stability, b.ta.beat_stability), 0.55, 1.0))
    score = 100 * (0.34 * tempo + 0.32 * (1 - key_cost) + 0.2 * min(1.0, sung / 0.8) + 0.14 * beat) * steady
    far = genre_gap(*genres) == 2
    score -= 4 if far else 0
    pace = "half" if k == 2.0 else "double" if k == 0.5 else ""
    why = [f"{v.ta.bpm:.0f} and {b.ta.bpm:.0f} BPM" + (f", counted in {pace} time" if pace else "")
           + (", the same tempo" if gap < 0.01 else f", {100 * gap:.0f}% apart"),
           {"same": "the same key", "relative": "related keys", "adjacent": "neighbouring keys",
            "unknown": "one key is unclear", "boost": "keys two steps apart", "diagonal": "keys almost fit",
            "clash": "the keys clash"}[rel]
           + (f" once the voice moves {abs(shift)} semitone{'s' if abs(shift) > 1 else ''} {'up' if shift > 0 else 'down'}"
              if shift else "")]
    why.append("a hook that is sung all the way" if sung > 0.75 else "a hook with room between the lines")
    if beat < 0.5:
        why.append("the beat is thin without its voice")
    if steady < 0.85:
        why.append("the tempo drifts a little")
    return Fit(i, j, round(float(np.clip(score, 0, 100)), 1), round(gap, 4), k, shift, rel, why)


def best_fit(cs, i: int, j: int, genres=("", "")) -> Fit | None:
    """The better way round of two songs."""
    both = [f for f in (fit(cs, i, j, genres), fit(cs, j, i, genres[::-1])) if f]
    return max(both, key=lambda f: f.score, default=None)


def _words(title: str) -> set[str]:
    t = re.sub(r"\b(ft|feat|featuring)\b.*", "", _clean(title).split(" - ")[-1], flags=re.I)
    return set(re.findall(r"\w+", t.casefold()))


def same_song(a, b) -> bool:
    """Two copies of one song (another file, a video's sound): nothing to remix there."""
    if a.fingerprint == b.fingerprint:
        return True
    x, y = sorted((_words(a.title), _words(b.title)), key=len)
    return bool(x) and (x == y or (len(x) >= 3 and x <= y))


def rank(cs, genres=None, n: int = 20, per_song: int = 4) -> list[Fit]:
    """The best pairs among these songs, no song more than `per_song` times."""
    g = list(genres or [""] * len(cs))
    found = []
    for i in range(len(cs)):
        for j in range(i + 1, len(cs)):
            f = None if same_song(cs[i].ta, cs[j].ta) else best_fit(cs, i, j, (g[i], g[j]))
            if f:
                found.append(f)
    found.sort(key=lambda f: -f.score)
    used, out = [0] * len(cs), []
    for f in found:
        if used[f.voice] < per_song and used[f.beat] < per_song:
            used[f.voice] += 1
            used[f.beat] += 1
            out.append(f)
            if len(out) >= n:
                break
    return out


# --------------------------------------------------------------------------- the plan

@dataclass
class Part:
    name: str                # intro, verse, build, hook, answer, break, outro
    bars: int                # bars of the grid
    beat_bar: int            # where in the beat song
    beat: str                # full, inst, drums, rest
    voice_bar: int | None    # where in the voice song
    start: int = 0           # grid bar, filled in by plan()


def _verse(c, hook_b: int, hook_n: int, n: int, skip: int = 0) -> int | None:
    """A sung stretch of n bars that is not the hook: the one before it if there is one."""
    hooks = [(b, b + h.end_bar - h.start_bar) for h in c.hooks for b in (h.start_bar, *h.repeats)
             if b <= hook_b < b + h.end_bar - h.start_bar or hook_b in h.repeats or b == hook_b]
    hooks.append((hook_b, hook_b + hook_n))
    found = []
    for b in range(0, c.ta.n_bars - n + 1):
        if (b - hook_b) % 4 or any(b < e and b + n > s for s, e in hooks):
            continue
        sung = _sung(c, b, n)
        if sung < 0.3:
            continue
        found.append((sung + (0.15 if b + n <= hook_b else 0) + (0.1 if (b - hook_b) % 8 == 0 else 0)
                      - 0.12 * _cut_lines(c, b, n), b))
    found.sort(reverse=True)
    picks: list[int] = []
    for _, b in found:                       # other versions take another verse, not one bar over
        if all(abs(b - p) >= n // 2 for p in picks):
            picks.append(b)
    return picks[skip % len(picks)] if picks else None


def _groove(c, drop: int, n: int, skip: int = 0) -> int:
    """A steady stretch of beat a little under the drop, for the verse."""
    lv = _beat_level(c)
    top = float(lv[drop:drop + 16].mean())
    found = []
    for b in range(0, len(lv) - n + 1):
        if (b - drop) % 4:
            continue
        seg = lv[b:b + n]
        m = float(seg.mean())
        over = max(0, min(b + n, drop + 16) - max(b, drop)) / n
        found.append((-abs(m - (top - 3.0)) - 0.6 * max(0.0, m - float(seg.min()) - 4.0) - 4.0 * over, b))
    found.sort(reverse=True)
    picks: list[int] = []
    for _, b in found:
        if all(abs(b - p) >= n for p in picks):
            picks.append(b)
    return picks[skip % min(3, len(picks))] if picks else drop


def plan(cv, cb, f: Fit, length: str = "full", variant: int = 0) -> list[Part]:
    """The remix as parts on the grid. `variant` picks other verses and grooves for another take."""
    def vb(bars: int) -> int:                # grid bars to bars of the voice song
        return max(1, round(bars / f.k))

    hb, hn, _ = _hook(cv)
    hook_grid = 16 if round(hn * f.k) >= 16 else 8
    drop, _ = _drop(cb)
    groove = _groove(cb, drop, 16, variant)
    long = length != "short"
    vn = 16 if long else 8
    verse = _verse(cv, hb, hn, vb(vn), variant)
    if verse is None and vn == 16:
        vn, verse = 8, _verse(cv, hb, hn, vb(8), variant)
    pre = hb - vb(4)
    parts = [Part("intro", 8 if long else 4, groove, "inst", None)]
    if verse is not None:
        parts.append(Part("verse", vn, groove, "inst", verse))
        # The four bars that lead into the hook, unless the verse already ends on them.
        lead = pre if pre >= 0 and not (verse < hb and verse + vb(vn) > pre) and _sung(cv, pre, vb(4)) > 0.2 else None
        parts.append(Part("build", 4, groove + 8, "rest", lead))
    else:
        parts.append(Part("build", 4, groove + 8, "rest", pre if pre >= 0 else None))
    hooks = 16 // hook_grid
    parts += [Part("hook", hook_grid, drop + (i * hook_grid) % 16, "inst", hb) for i in range(hooks)]
    if long:
        bh = _hook(cb)
        if bh[0] >= 0:
            parts.append(Part("answer", 8, bh[0], "full", None))
        second = _verse(cv, hb, hn, vb(8), variant + 1)
        parts.append(Part("break", 8, groove, "rest", second if second is not None else hb))
        parts += [Part("hook", hook_grid, drop + (i * hook_grid) % 16, "inst", hb) for i in range(hooks)]
    parts.append(Part("outro", 8 if long else 4, groove, "inst", None))
    at = 0
    for p in parts:
        p.start = at
        p.beat_bar = int(np.clip(p.beat_bar, 0, max(0, cb.ta.n_bars - p.bars)))
        at += p.bars
    return parts


# --------------------------------------------------------------------------- audio

def _beat_times(ta, bar: int, lo: int, hi: int) -> np.ndarray:
    """Times of beats lo..hi counted from the first beat of `bar`; past the ends they go on evenly."""
    beats = np.asarray(ta.beats, float)
    i0 = ta.bar_beat_index(min(bar, len(ta.downbeats) - 1))
    step = float(np.median(np.diff(beats)))
    idx = np.arange(i0 + lo, i0 + hi + 1)
    t = beats[np.clip(idx, 0, len(beats) - 1)]
    return t + np.where(idx < 0, idx, np.where(idx >= len(beats), idx - len(beats) + 1, 0)) * step


def lay(x: np.ndarray, ta, bar: int, beats: int, k: float, T: float, before: int = 0, after: int = 0,
        shift: int = 0, voice: bool = False) -> np.ndarray:
    """`beats` grid beats of a song from `bar` on, with its beats moved onto a grid of T seconds,
    plus `before` and `after` grid beats around it. One beat of the song covers k grid beats."""
    import pedalboard

    lo, hi = -int(np.ceil(before / k)), int(np.ceil((beats + after) / k))
    tin = _beat_times(ta, bar, lo, hi)
    tout = np.arange(lo, hi + 1) * k * T
    want = int(round((before + beats + after) * T * SR))
    off = int(round((-before * T - tout[0]) * SR))       # where the wanted part starts in the laid audio
    rates = np.diff(tin) / np.diff(tout)
    steady = np.abs(tin - tin[0] - (tout - tout[0])).max() < 0.004
    i0, i1 = int(round(tin[0] * SR)), int(round(tin[-1] * SR))
    if steady:
        i1 = i0 + off + want
    seg = np.zeros((2, max(1, i1 - i0)), np.float32)
    a, b = max(0, i0), min(x.shape[1], i1)
    if b > a:
        seg[:, a - i0:b - i0] = x[:, a:b]
    if shift or not steady:
        ts = (np.arange(seg.shape[1]) + i0) / SR
        fac = rates[np.clip(np.searchsorted(tin, ts, side="right") - 1, 0, len(rates) - 1)].astype(np.float64)
        seg = pedalboard.time_stretch(seg, SR, stretch_factor=fac, pitch_shift_in_semitones=float(shift),
                                      high_quality=True, preserve_formants=voice)
    out = np.zeros((2, want), np.float32)
    got = seg[:, off:off + want]
    out[:, :got.shape[1]] = got
    return out


def _to_grid(ta, bar: int, k: float, T: float, t: float) -> float:
    """A moment of a song as seconds on the grid from the first beat of `bar`."""
    beats = _beat_times(ta, bar, -16, 200)
    return float(np.interp(t, beats, np.arange(-16, 201) * k * T))


def _voice_span(c, p: Part, k: float, T: float) -> tuple[float, float]:
    """When the voice of a part starts and stops, in grid seconds from the part's start: a pickup
    before the bar line comes along, and a last line may finish, but no word is cut if it can be helped."""
    from .vocals import break_near

    n = p.bars * 4 * T
    t0 = float(_beat_times(c.ta, p.voice_bar, 0, 0)[0])
    t1 = float(_beat_times(c.ta, p.voice_bar, round(p.bars * 4 / k), round(p.bars * 4 / k))[0])
    beat = 60.0 / c.ta.bpm
    grid = lambda t: _to_grid(c.ta, p.voice_bar, k, T, t)
    a, b = -0.02, n
    for ln in c.vm.lines:
        if ln.start < t0 < ln.end:
            if t0 - ln.start <= 2.5 * beat:
                a = grid(ln.start) - 0.03                        # a pickup
            else:
                g = break_near(c.vm, t0, beat)
                a = grid(g) if g is not None else -0.02
        if ln.start < t1 < ln.end:
            if t1 - ln.start <= 2.5 * beat:
                b = grid(ln.start) - 0.03                        # the next line's pickup: leave it out
            elif ln.end - t1 <= 2.0 * beat:
                b = grid(ln.end) + 0.05
            else:
                g = break_near(c.vm, t1, beat)
                b = grid(g) if g is not None else n
    return a, b


def _fade(y: np.ndarray, a: int, b: int, n_in: int, n_out: int) -> None:
    """Silence outside [a, b), with fades inside, in place."""
    a, b = max(0, a), min(y.shape[1], b)
    y[:, :a] = 0
    y[:, b:] = 0
    n_in, n_out = min(n_in, (b - a) // 2), min(n_out, (b - a) // 2)
    if n_in > 0:
        y[:, a:a + n_in] *= np.sin(0.5 * np.pi * np.linspace(0, 1, n_in, dtype=np.float32))
    if n_out > 0:
        y[:, b - n_out:b] *= np.cos(0.5 * np.pi * np.linspace(0, 1, n_out, dtype=np.float32))


def _rms(y: np.ndarray) -> float:
    """Level of the parts that sound (the quiet half of a voice track is pauses)."""
    h = SR // 10
    n = y.shape[1] // h
    if n < 1:
        return 1e-6
    e = np.mean(y[:, :n * h].reshape(2, n, h) ** 2, axis=(0, 2))
    on = e[e > e.max() * 0.02]
    return float(np.sqrt(on.mean())) + 1e-6 if len(on) else 1e-6


class _Song:
    """A song's audio at the level every song gets, split into what the remix uses."""

    def __init__(self, ta):
        from . import audio, stems
        from .render import TARGET_LUFS

        x = audio.load(ta.path)
        g = np.float32(10 ** ((TARGET_LUFS - ta.lufs) / 20) if np.isfinite(ta.lufs) else 1.0)
        self.ta = ta
        self.vox = stems.separate_vocals(ta.path, x) * g
        self.full = x * g
        self._drums = None
        self._g = g

    @property
    def drums(self) -> np.ndarray:
        from . import stems

        if self._drums is None:
            self._drums = stems.separate_drums(self.ta.path) * self._g
        return self._drums

    def stem(self, name: str) -> np.ndarray:
        if name == "full":
            return self.full
        if name == "voice":
            return self.vox
        if name == "drums":
            return self.drums
        inst = self.full - self.vox
        return inst - self.drums if name == "rest" else inst


def _sweep_low(y: np.ndarray, points: list[tuple[float, float]]) -> np.ndarray:
    """High-pass whose strength follows points (seconds, 0..1): 1 takes the low end out."""
    from scipy.signal import butter, sosfiltfilt

    w = np.interp(np.arange(y.shape[1]) / SR, [t for t, _ in points], [v for _, v in points]).astype(np.float32)
    thin = sosfiltfilt(butter(2, 320, "high", fs=SR, output="sos"), y, axis=-1).astype(np.float32)
    return y * (1 - w) + thin * w


def _duck(beat: np.ndarray, voice: np.ndarray, depth: float = 0.35) -> np.ndarray:
    """Make room for the voice: while it sounds, the beat's 900 Hz to 4.5 kHz steps back."""
    from scipy.ndimage import uniform_filter1d
    from scipy.signal import butter, sosfiltfilt

    env = uniform_filter1d(np.abs(voice).max(axis=0), int(0.12 * SR))
    env = np.clip(env / (np.percentile(env, 95) + 1e-6), 0, 1).astype(np.float32)
    band = sosfiltfilt(butter(1, [900, 4500], "band", fs=SR, output="sos"), beat, axis=-1).astype(np.float32)
    return beat - band * env * depth


def render(cv, cb, f: Fit, parts: list[Part], step=lambda share: None) -> tuple[np.ndarray, float, dict]:
    """(audio, seconds per beat, measured facts) of a planned remix. `step` gets the share done and may raise."""
    import pedalboard
    import pyloudnorm

    from .livemix import _root_hz
    from .render import _reverb, impact, limit, riser

    ta, tb = cv.ta, cb.ta
    Tb = float(np.median(np.diff(tb.beats)))
    Tv = float(np.median(np.diff(ta.beats))) / f.k       # the voice song's own pace, in grid beats
    share = float(np.clip((f.stretch - SPLIT_FROM) / max(f.stretch, 1e-6), 0, 1))
    move = float(np.clip(np.log(Tv / Tb) * share, -SPLIT_MOST, SPLIT_MOST))
    T = Tb * float(np.exp(move))
    bar = 4 * T
    step(0.02)
    V = _Song(ta)
    step(0.12)
    B = _Song(tb)
    step(0.2)
    total = int(round((sum(p.bars for p in parts) * bar + 4.0) * SR))
    beat = np.zeros((2, total), np.float32)
    voice = np.zeros((2, total), np.float32)
    edge = int(0.006 * SR)
    cache: dict[tuple, np.ndarray] = {}
    vcache: dict[tuple, np.ndarray] = {}

    spans = []
    for p in parts:
        if p.voice_bar is not None:
            a, b = _voice_span(cv, p, f.k, T)
            spans.append([p, p.start * bar + a, p.start * bar + b])
    for (p, a, b), nxt in zip(spans, spans[1:]):
        if b > nxt[1]:                       # the next part's pickup wins over this one's tail
            spans[[s[0] is p for s in spans].index(True)][2] = nxt[1]

    for n, p in enumerate(parts):
        key = (p.beat_bar, p.bars, p.beat)
        if key not in cache:
            cache[key] = lay(B.stem(p.beat), tb, p.beat_bar, p.bars * 4, 1.0, T, after=1)
        y = cache[key].copy()
        s0, body = int(round(p.start * bar * SR)), int(round(p.bars * bar * SR))
        secs = p.bars * bar
        if p.name == "intro":
            y = _sweep_low(y, [(0, 1), (secs / 2, 1), (secs - bar, 0.25), (secs - 0.02, 0)])
        elif p.name == "outro":
            y = _sweep_low(y, [(0, 0), (secs / 4, 0), (secs / 2, 1), (secs, 1)])
            y[:, :body] *= np.interp(np.arange(body) / SR, [0, secs / 2, secs], [1, 0.9, 0]).astype(np.float32)
        elif p.name == "build":
            # Drums thin out into a climbing beat: whole, then half, then quarter notes.
            hits = _roll(lay(B.stem("drums"), tb, p.beat_bar, 4, 1.0, T), T, p.bars)
            y[:, :hits.shape[1]] += hits
            y = _sweep_low(y, [(0, 0.3), (secs, 1)])
        end = body - (int(0.5 * T * SR) if p.name in ("build", "break") else 0)   # a breath before the hook
        last = n == len(parts) - 1
        _fade(y, 0, end if p.name in ("build", "break") or last else min(body + edge, y.shape[1]),
              0 if n == 0 else edge, 2 * edge if p.name in ("build", "break") else edge)
        m = min(y.shape[1], total - s0)
        beat[:, s0:s0 + m] += y[:, :m]
        step(0.2 + 0.3 * (n + 1) / len(parts))

    for n, (p, a, b) in enumerate(spans):
        key = (p.voice_bar, p.bars)
        if key not in vcache:
            vcache[key] = lay(V.vox, ta, p.voice_bar, p.bars * 4, f.k, T, before=4, after=4, shift=f.shift, voice=True)
        y = vcache[key].copy()
        at = (p.start * 4 - 4) * T            # grid time of the piece's first sample
        _fade(y, int((a - at) * SR), int((b - at) * SR), int(0.02 * SR), int(0.06 * SR))
        s0 = int(round(at * SR))
        o = max(0, -s0)
        m = min(y.shape[1] - o, total - s0 - o)
        voice[:, s0 + o:s0 + o + m] += y[:, o:o + m]
        step(0.5 + 0.3 * (n + 1) / max(1, len(spans)))

    # One voice level through the whole remix, a shade under the drop's beat.
    hook = next(p for p in parts if p.name == "hook")
    h0, h1 = int(hook.start * bar * SR), int((hook.start + hook.bars) * bar * SR)
    beat_lv = _rms(beat[:, h0:h1])
    board = pedalboard.Pedalboard([pedalboard.HighpassFilter(110), pedalboard.Compressor(-22, 2.5, 8, 120)])
    voice = board(voice / _rms(voice) * 0.1, SR).astype(np.float32)
    voice *= beat_lv * 0.95 / _rms(voice)
    wet = _reverb(voice)[:, :total]
    beat = _duck(beat, voice)
    step(0.86)
    fx = np.zeros_like(beat)

    def put(t: float, y: np.ndarray) -> None:
        i = int(round(t * SR))
        o = max(0, -i)
        m = min(y.shape[1] - o, total - i - o)
        if m > 0:
            fx[:, i + o:i + o + m] += y[:, o:o + m]

    for n, p in enumerate(parts):
        t = p.start * bar
        if p.name in ("build", "break"):
            r = min(4, p.bars) * bar
            put(t + p.bars * bar - r, riser(r, 0.32 * beat_lv, seed=n))
        if p.name == "hook" and parts[n - 1].name in ("build", "break"):
            put(t, impact(2.0, min(0.5, 2.0 * beat_lv), _root_hz(tb)))
    mix = beat + voice + 0.09 * wet + fx
    lufs = pyloudnorm.Meter(SR).integrated_loudness(mix.T.astype(np.float64))
    if np.isfinite(lufs):
        mix *= np.float32(10 ** (min(12.0, LUFS - lufs) / 20))
    mix = limit(mix)
    n_out = min(total, int(0.5 * SR))
    mix[:, -n_out:] *= np.linspace(1, 0, n_out, dtype=np.float32)
    step(0.93)
    facts = {"lufs": round(float(pyloudnorm.Meter(SR).integrated_loudness(mix.T.astype(np.float64))), 1),
             "peak": round(float(np.abs(mix).max()), 3), "bpm": round(60 / T, 1),
             "voice_under_beat_db": round(20 * float(np.log10(_rms(voice[:, h0:h1]) / _rms(beat[:, h0:h1]))), 1)}
    return mix, T, facts


def _roll(one_bar: np.ndarray, T: float, bars: int) -> np.ndarray:
    """The drums' first beat as a roll that gets faster over the bars, quieter at first."""
    out = np.zeros((2, int(round(bars * 4 * T * SR))), np.float32)
    hit = one_bar[:, :int(T * SR)]
    t, end = 0.0, bars * 4.0 - 0.5
    while t < end - 1e-6:
        left = bars * 4 - t
        d = 1.0 if left > bars * 2 else 0.5 if left > bars else 0.25
        n = int(min(d, end - t) * T * SR)
        y = hit[:, :n].copy()
        _fade(y, 0, n, 0, min(n // 4, 400))
        i = int(round(t * T * SR))
        y = y[:, :out.shape[1] - i]
        out[:, i:i + y.shape[1]] += y * (0.45 + 0.4 * t / (bars * 4))
        t += d
    return out


# --------------------------------------------------------------------------- making, keeping, saving

def root() -> Path:
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "remixes"


def _folder(ident) -> Path:
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        raise ValueError("That remix is gone. Make it again.")
    return root() / ident


def _info(ident) -> dict:
    try:
        return json.loads((_folder(ident) / "info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("That remix is gone. Make it again.") from None


def _clean(title: str) -> str:
    """A song's title without the tails downloads carry."""
    t = re.sub(r"[\(\[][^)\]]*(official|video|audio|lyric|visuali|remaster|\bhd\b|\b4k\b|explicit)[^)\]]*[\)\]]", "", title, flags=re.I)
    t = re.sub(r"^\d{1,3}\s*[-.]\s+", "", t)           # a track number
    t = re.sub(r"\s+", " ", t).strip(" -_")
    return t or title.strip() or "Untitled"


@contextlib.contextmanager
def _one_job(kind: str):
    global _job
    job = {"kind": kind, "stop": threading.Event()}
    with _job_lock:
        if _job is not None:
            raise ValueError("MyDJ is still busy with the last remix. Stop it or wait a moment.")
        _job = job
    try:
        yield job["stop"]
    finally:
        with _job_lock:
            _job = None


def cancel() -> dict:
    with _job_lock:
        if _job is not None:
            _job["stop"].set()
    return {"cancelled": True}


def _learn(s, paths: list[str], stop: threading.Event, say) -> tuple[list, list[dict]]:
    """Contexts of the songs (None where MyDJ could not read one) and what went wrong."""
    cs, bad = [], []
    for i, p in enumerate(paths):
        if stop.is_set():
            raise Cancelled
        if not Path(p).is_file():
            bad.append({"path": p, "why": "the file is not there any more"})
            cs.append(None)
            continue
        known = p in s.ctx
        if not known:
            say(i, p)
            r = s.analyze_first([p])[0]
            if r.get("error"):
                bad.append({"path": p, "why": str(r["error"])[:200]})
        cs.append(s.ctx.get(p))
    return cs, bad


def pairs(s, paths: list[str], genres: dict | None = None, n: int = 20) -> dict:
    """The best pairs among the chosen songs. Songs MyDJ has not listened to yet are learned first."""
    from .genre import fill

    paths = list(dict.fromkeys(str(p) for p in paths))[:PAIR_SONGS]
    if len(paths) < 2:
        raise ValueError("Choose at least two songs")
    with _one_job("pairs") as stop:
        try:
            cs, bad = _learn(s, paths, stop, lambda i, p: s.out.event("remix", stage="learn", i=i, n=len(paths), path=p))
        except Cancelled:
            return {"cancelled": True, "pairs": [], "skipped": []}
        keep = [(p, c) for p, c in zip(paths, cs) if c is not None]
        tags = fill([c.ta for _, c in keep], [c for _, c in keep], [(genres or {}).get(p, "") for p, _ in keep])
        found = rank([c for _, c in keep], tags, n)
    out = [{"voice": keep[f.voice][0], "beat": keep[f.beat][0], "score": f.score, "why": f.why} for f in found]
    return {"pairs": out, "skipped": bad}


def make(s, a: str, b: str, voice: str = "", length: str = "full", variant: int = 0) -> dict:
    """Remix two songs and keep the result for listening. Returns its info."""
    from . import audio, serve

    a, b = str(a), str(b)
    if os.path.normcase(a) == os.path.normcase(b):
        raise ValueError("Choose two different songs")
    with _one_job("make") as stop:
        ident = secrets.token_hex(16)
        folder = root() / ident

        def tell(stage: str, done: float) -> None:
            if stop.is_set():
                raise Cancelled
            s.out.event("remix", stage=stage, done=round(done, 3), id=ident)

        try:
            tell("learn", 0)
            cs, bad = _learn(s, [a, b], stop, lambda i, p: s.out.event("remix", stage="learn", i=i, n=2, path=p))
            if bad:
                raise ValueError(f"MyDJ could not read {Path(bad[0]['path']).name}: {bad[0]['why']}")
            way = [fit(cs, 0, 1), fit(cs, 1, 0)]
            if voice:
                f = way[0 if os.path.normcase(str(voice)) == os.path.normcase(a) else 1]
            else:
                f = max([w for w in way if w], key=lambda w: w.score, default=None)
            if f is None:
                raise ValueError(_why_not(cs, voice and (0 if os.path.normcase(str(voice)) == os.path.normcase(a) else 1)))
            serve.background_priority()
            folder.mkdir(parents=True)
            if shutil.disk_usage(folder).free < SPARE:
                raise RuntimeError("The disk is almost full. Free some space and try again.")
            cv, cb = cs[f.voice], cs[f.beat]
            parts = plan(cv, cb, f, length, max(0, int(variant)))
            mix, T, facts = render(cv, cb, f, parts, lambda d: tell("mix", d))
            audio.save_wav(folder / "mix.wav", mix)
            tell("mix", 0.98)
            info = {"id": ident, "title": f"{_clean(cv.ta.title)} x {_clean(cb.ta.title)}", "made": int(time.time()),
                    "duration": round(mix.shape[1] / SR, 2), "voice": cv.ta.path, "beat": cb.ta.path,
                    "voice_title": cv.ta.title, "beat_title": cb.ta.title, "score": f.score, "why": f.why,
                    "length": "short" if length == "short" else "full", "variant": max(0, int(variant)),
                    "parts": [{"name": p.name, "start": round(p.start * 4 * T, 3), "end": round((p.start + p.bars) * 4 * T, 3)}
                              for p in parts],
                    "peaks": _peaks(mix), "facts": facts, "saved": ""}
            _write_info(folder, info)
            _sweep(ident)
            return info
        except BaseException as e:
            shutil.rmtree(folder, ignore_errors=True)
            if isinstance(e, Cancelled):
                return {"cancelled": True}
            if isinstance(e, OSError) and e.errno == 28:
                raise RuntimeError("The disk is full. Free some space and try again.") from e
            raise


def _why_not(cs, voice) -> str:
    """Plain words for two songs that cannot be remixed."""
    from .compat import tempo_gap

    a, b = cs
    gap, _ = tempo_gap(a.ta.bpm, b.ta.bpm)
    if gap > MAX_STRETCH:
        return f"These two are too far apart in tempo ({a.ta.bpm:.0f} and {b.ta.bpm:.0f} BPM). Try another pair."
    if min(a.ta.n_bars, b.ta.n_bars) < 24:
        return "One of these songs is too short for a remix."
    who = cs[voice] if isinstance(voice, int) else None
    return (f"MyDJ found no singing in {who.ta.title} to work with. Try it the other way round." if who is not None
            else "MyDJ found no singing in either song. A remix needs a voice.")


def _peaks(mix: np.ndarray, n: int = 600) -> list[int]:
    m = np.abs(mix).max(axis=0)
    w = max(1, len(m) // n)
    k = len(m) // w
    return np.round(100 * m[:k * w].reshape(k, w).max(axis=1)).astype(int).tolist()


def _write_info(folder: Path, info: dict) -> None:
    tmp = folder / "info.tmp"
    tmp.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / "info.json")


def listing() -> list[dict]:
    """Remixes waiting here, newest first."""
    out = []
    for d in root().iterdir() if root().is_dir() else []:
        if _ID.fullmatch(d.name):
            with contextlib.suppress(ValueError):
                out.append(_info(d.name))
    return sorted(out, key=lambda i: -i["made"])


def _sweep(keep: str) -> None:
    """The oldest remixes go when there are more than KEEP, and so does what a crash left."""
    have = [i["id"] for i in listing()]
    gone = set(have[KEEP:]) - {keep}
    for d in root().iterdir():
        if d.is_dir() and _ID.fullmatch(d.name) and (d.name in gone or (d.name not in have and d.name != keep)):
            shutil.rmtree(d, ignore_errors=True)


def drop(ident) -> dict:
    _info(ident)
    shutil.rmtree(_folder(ident), ignore_errors=True)
    return {"dropped": True}


def save(ident, name: str = "", file: str = "") -> dict:
    """Write a remix as a file: where the save dialog said, or into Remixes in the music folder."""
    from .audio import _ffmpeg
    from .ytsource import default_library, safe_name

    info = _info(ident)
    title = " ".join(str(name).split())[:140] or f"{info['title']} (MyDJ remix)"
    if file:
        out = Path(str(file))
        if out.suffix.lower() not in FORMATS:
            out = out.with_name(out.name + ".mp3")
        if not out.is_absolute() or not out.parent.is_dir():
            raise ValueError("That folder is not there any more. Choose another one.")
    else:
        folder = default_library() / "Remixes"
        folder.mkdir(parents=True, exist_ok=True)
        stem = safe_name(title)
        out = folder / f"{stem}.mp3"
        k = 2
        while out.exists():
            out = folder / f"{stem} ({k}).mp3"
            k += 1
    src = _folder(ident) / "mix.wav"
    if shutil.disk_usage(out.parent).free < src.stat().st_size + (64 << 20):
        raise RuntimeError("There is not enough space on that disk. Free some space or choose another folder.")
    tmp = out.with_name(f".{ident[:8]}{out.suffix}")
    try:
        with tempfile.TemporaryFile() as err:
            r = subprocess.run(
                [_ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-i", f"file:{src}",
                 "-metadata", f"title={title}", "-metadata", "artist=MyDJ", "-metadata", "album=MyDJ remixes",
                 *FORMATS[out.suffix.lower()], "-y", f"file:{tmp}"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, check=False, timeout=600,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode:
                err.seek(0)
                print("remix save:", err.read().decode("utf-8", "replace")[-500:], file=sys.stderr, flush=True)
                raise RuntimeError("The remix could not be saved there. Try another folder.")
        tmp.replace(out)
    except OSError as e:
        raise RuntimeError("The remix could not be saved there: the folder is read only or the disk is full.") from e
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
    info["saved"] = str(out)
    _write_info(_folder(ident), info)
    return {"file": str(out), "folder": str(out.parent)}


def samples(ident) -> tuple[Path, int]:
    """(file, frames) for playing it."""
    import soundfile as sf

    f = _folder(ident) / "mix.wav"
    if not f.is_file():
        raise ValueError("That remix is gone. Make it again.")
    return f, sf.info(str(f)).frames
