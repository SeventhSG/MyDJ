"""Scratching, the way a DJ's two hands do it: one on the record, one on the crossfader.

What makes a scratch a scratch and not a clip played backwards:
  the sound    one short, sharp sound (a word's attack, a snare) with silence before it on the
               record. The needle rests in that silence, so every push starts with the attack.
  the record   16th-note strokes, forward and back. The hand speeds up and slows down smoothly, so
               the pitch sweeps up from nothing to about 2 to 3 times normal and back down on every
               stroke. It is never a constant speed.
  the fader    cuts in 2 to 3 ms, and where it cuts is the technique:
                 baby       fader open all the time
                 chirp      closes just before the push ends, opens again once the pull is moving
                 flare      open, one quick click shut in the middle of each stroke
                 transform  the fader taps a slow stroke into short bursts
                 cut        only the push is heard, the pull back is silent
  the rhythm   phrases of whole beats counted back from the landing, so the last stroke always
               ends on the one.

app/src-tauri/src/scratch.rs is the same thing for the live pads. Keep the two alike.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, resample_poly, sosfilt

# One beat of hand work: (length in beats, fader) per stroke; strokes go forward, back, forward...
O, X, C, K, T = "open", "shut", "chirp", "click", "taps"
UNITS = {
    "two": ((0.5, O), (0.5, O)),
    "lean": ((0.375, O), (0.125, O), (0.25, O), (0.25, O)),
    "four": ((0.25, O),) * 4,
    "chirp2": ((0.5, C), (0.5, C)),
    "chirp4": ((0.25, C),) * 4,
    "flare": ((0.5, K), (0.5, K)),
    "taps": ((0.5, T), (0.5, T)),
    "cut2": ((0.25, O), (0.25, X), (0.25, O), (0.25, X)),
    "cut3": ((0.25, O), (0.25, X), (0.125, O), (0.125, X), (0.125, O), (0.125, X)),
}
# The phrase, last beat first. Longer scratches go round again.
PHRASES = {
    "baby": ("four", "two", "four", "lean"),
    "chirp": ("chirp4", "chirp2", "chirp4", "flare"),
    "cut": ("cut3", "cut2", "taps", "cut2"),
}
LEAD = 0.012            # needle rests this far before the attack (record seconds)
PUSH = 1.75             # average record speed of a push (its peak is about 1.6 times that)
PULL_MAX = 2.6          # and the most a short pull may average
REACH = 0.30            # longest stroke (record seconds)
FADER_S = 0.0025
OVER = 4                # the record is read at four times the rate: fast strokes must not alias


def strokes(dur: float, beat: float, style: str) -> list[tuple[float, float, str]]:
    """The phrase as (start, end, fader), in seconds from the start of a scratch `dur` long. Always
    an even number of strokes: the record is back at its start when the music lands."""
    while beat > 0.80:
        beat /= 2
    while beat < 0.32:
        beat *= 2
    names = PHRASES.get(style, PHRASES["baby"])
    out: list[tuple[float, float, str]] = []
    end, k = dur, 0
    while end >= beat * 0.999:
        a = end - beat
        unit = []
        for ln, fader in UNITS[names[k % len(names)]]:
            unit.append((a, a + ln * beat, fader))
            a += ln * beat
        out = unit + out
        end, k = end - beat, k + 1
    if end >= 0.45 * beat or not out:                     # a pair for the piece of a beat in front
        fader = C if style == "chirp" else O
        out = [(0.0, end / 2, fader), (end / 2, end, X if style == "cut" else fader)] + out
    elif end > 1e-6:                                      # too short for a stroke: a slower first push
        out[0] = (0.0, out[0][1], out[0][2])
    return out


def _fader(u: np.ndarray, kind: str, forward: bool) -> np.ndarray:
    if kind == X:
        return np.zeros_like(u)
    if kind == C:
        return ((u < 0.72) if forward else (u > 0.28)).astype(float)
    if kind == K:
        return (np.abs(u - 0.5) > 0.09).astype(float)
    if kind == T:
        return ((u * 3) % 1.0 < 0.62).astype(float)
    return np.ones_like(u)


def motion(dur: float, beat: float, style: str, n: int, rate: float, reach: float = REACH,
           seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """(record position in seconds from the needle's rest point, crossfader) for n samples."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / rate
    pos, gate = np.zeros(n), np.zeros(n)
    st = strokes(dur, beat, style)
    for k in range(0, len(st) - 1, 2):
        (a, m, f1), (m2, b, f2) = st[k], st[k + 1]
        d = min(PUSH * (m - a), PULL_MAX * (b - m2), REACH, reach)
        d *= rng.uniform(0.93, 1.05)    # no two pushes are exactly alike
        for x0, x1, fader, fwd in ((a, m, f1, True), (m2, b, f2, False)):
            i0, i1 = int(round(x0 * rate)), min(n, int(round(x1 * rate)))
            if i1 <= i0:
                continue
            u = np.clip((t[i0:i1] - x0) / (x1 - x0), 0.0, 1.0)
            # The push is thrown a little early, the pull is even. Speed is zero at both ends.
            v = u ** 0.88 if fwd else u
            s = 0.5 * (1 - np.cos(np.pi * v))
            pos[i0:i1] = d * (s if fwd else 1 - s)
            gate[i0:i1] = _fader(u, fader, fwd)
    w = max(1, int(FADER_S * rate / 2))
    return pos, uniform_filter1d(uniform_filter1d(gate, w), w)


def find_attack(x: np.ndarray, sr: int, at: float, before: float, after: float) -> float:
    """The sharpest attack near `at` (seconds): where the level jumps most against the 40 ms before
    it, and stays up. Falls back to `at` when there is nothing to hear."""
    i0 = max(0, int((at - before - 0.05) * sr))
    i1 = min(x.shape[1], int((at + after + 0.15) * sr))
    if i1 - i0 < int(0.2 * sr):
        return at
    m = np.diff(x[:, i0:i1].mean(axis=0).astype(np.float64), prepend=0.0)      # bright sounds count more
    m = m + 0.05 * x[:, i0:i1].mean(axis=0)
    h = max(1, int(0.004 * sr))
    k = len(m) // h
    e = np.sqrt((m[:k * h].reshape(k, h) ** 2).mean(axis=1))
    if e.max() < 1e-5:
        return at
    best, where = 0.0, None
    floor = 0.03 * e.max()
    for j in range(10, k - 30):
        ts = (i0 + j * h) / sr
        if not (at - before <= ts <= at + after):
            continue
        rise = e[j:j + 5].mean() / (e[j - 10:j].mean() + floor)
        score = np.sqrt(rise) * (0.5 * e[j:j + 5].mean() + 0.5 * e[j:j + 30].mean())
        if score > best:
            best, where = score, ts
    return at if where is None else where


def _breath(n: int, sr: int) -> np.ndarray:
    """The hiss of a hard consonant ("fff-ahh"), printed on the record under the sound: noise around
    the formants of an open vowel. It gives soft words the edge a scratch is heard by, and being on
    the record it sweeps with the hand like everything else."""
    rng = np.random.default_rng(11)
    w = rng.normal(0, 1, n + 2000)
    y = sum(g * sosfilt(butter(2, band, "band", fs=sr, output="sos"), w)
            for band, g in (((650, 1100), 1.0), ((1100, 1700), 0.8), ((2300, 3400), 0.9), ((3800, 6000), 0.6)))
    y = y[2000:]
    t = np.arange(n) / sr
    y *= np.minimum(1, t / 0.004) * (0.45 + 0.55 * np.exp(-t / 0.05))
    return y / (np.sqrt(np.mean(y ** 2)) + 1e-9)


def cut_record(x: np.ndarray, sr: int, at: float, search: tuple[float, float], level: float,
               breath: float = 0.22) -> np.ndarray:
    """Press the scratch record: the sound at the sharpest attack near `at`, silence before it, its
    bass out of the way of the beat, at `level` (RMS). Starts LEAD before the attack."""
    t0 = find_attack(x, sr, at, *search) - LEAD
    n = int((REACH + 0.06) * sr)
    pad = int(0.05 * sr)
    i0 = int(round(t0 * sr))
    y = np.zeros((2, pad + n))
    a, b = max(0, i0 - pad), min(x.shape[1], i0 + n)
    if b > a:
        y[:, a - (i0 - pad):b - (i0 - pad)] = x[:, a:b]
    y = sosfilt(butter(2, 140, "high", fs=sr, output="sos"), y, axis=-1)[:, pad:]
    t = np.arange(n) / sr
    y *= np.clip(t / LEAD, 0, 1) ** 2                       # silence in front of the attack
    body = y[:, int(LEAD * sr):int(0.2 * sr)]
    rms = float(np.sqrt(np.mean(body ** 2)))
    if rms < 1e-4:
        rms, y = 1.0, np.zeros_like(y)                      # nothing here: the breath alone
    y = y / rms
    y += breath * _breath(n, sr) * np.clip(t / LEAD, 0, 1) ** 2
    y = np.tanh(0.8 * y) / 0.8                              # a hot record: evens the sound out
    return y * level


def play(rec: np.ndarray, pos: np.ndarray, gate: np.ndarray, sr: int) -> np.ndarray:
    """Read the record along `pos` (seconds, at OVER times the rate). The cartridge puts out more the
    faster the groove goes by, and nothing at all when it stands still."""
    idx = np.clip(pos * sr, 0, rec.shape[1] - 4) + 1
    r = np.pad(rec, ((0, 0), (1, 2)))
    i = np.floor(idx).astype(np.int64)
    f = idx - i
    p0, p1, p2, p3 = r[:, i - 1], r[:, i], r[:, i + 1], r[:, i + 2]
    y = p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0)))
    v = np.abs(np.gradient(pos)) * sr * OVER
    y *= np.minimum(v, 1.6) ** 0.7 * gate
    return sosfilt(butter(2, 11000, "low", fs=sr, output="sos"), resample_poly(y, 1, OVER, axis=-1), axis=-1)


def render(x: np.ndarray, sr: int, at: float, dur: float, beat: float, style: str, level: float,
           reach: float = REACH, seed: int = 0) -> np.ndarray:
    """A whole scratch, stereo, `dur` seconds, on the sound near `at` in x."""
    n = int(round(dur * sr))
    if n < 64:
        return np.zeros((2, max(n, 0)), np.float32)
    pos, gate = motion(dur, beat, style, n * OVER, sr * OVER, reach, seed)
    y = play(cut_record(x, sr, at, (0.06, 0.18), level), pos, gate, sr)[:, :n]
    f = int(0.002 * sr)
    y[:, :f] *= np.linspace(0, 1, f)
    y[:, -f:] *= np.linspace(1, 0, f)
    return y.astype(np.float32)
