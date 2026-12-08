"""Hook (chorus) detection and entry points for incoming tracks.

Method: per-bar features (beat-sliced chroma plus MFCC, z-scored) give a bar-level
self-similarity matrix. Repeated material shows up as stripes parallel to the main
diagonal, so for each block length L (16, 8) the similarity of the L-bar blocks
starting at bar i and bar j is the mean of the diagonal S[i+k, j+k]. Blocks with
enough non-overlapping, strong matches form a repeat group. Groups are scored on
repetition, strength, loudness, position and (optionally) vocal presence, then
de-duplicated so the same material is reported once.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass

import librosa
import numpy as np

from .analysis import TrackAnalysis

log = logging.getLogger(__name__)

HOOKS_VERSION = 1
MAX_HOOKS = 4
_SLICES = 4  # chroma slices per bar


@dataclass
class Hook:
    start_bar: int
    end_bar: int          # exclusive
    score: float          # higher = more hook-like
    repeats: list[int]    # start bars of the other occurrences of this same material
    energy_db: float      # mean bar energy over the hook


# --------------------------------------------------------------------------- features

def _bar_matrix(x: np.ndarray, sr: int, ta: TrackAnalysis) -> np.ndarray:
    """(n_bars, D) z-scored feature matrix: beat-sliced chroma and mean MFCC."""
    mono = x.mean(axis=0) if x.ndim == 2 else x
    sr2, hop = 22050, 512
    y = librosa.resample(mono.astype(np.float32), orig_sr=sr, target_sr=sr2)
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 2
    chroma = librosa.feature.chroma_stft(S=S, sr=sr2)
    mel = librosa.feature.melspectrogram(S=S, sr=sr2)
    mfcc = librosa.feature.mfcc(S=librosa.power_to_db(mel), n_mfcc=13)[1:]
    t = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr2, hop_length=hop)
    db = np.asarray(ta.downbeats, dtype=float)
    n = ta.n_bars
    ch = np.zeros((n, _SLICES * 12))
    mf = np.zeros((n, mfcc.shape[0]))
    for i in range(n):
        edges = np.linspace(db[i], db[i + 1], _SLICES + 1)
        for s in range(_SLICES):
            sel = (t >= edges[s]) & (t < edges[s + 1])
            if not sel.any():
                sel = np.zeros_like(t, dtype=bool)
                sel[min(np.searchsorted(t, edges[s]), len(t) - 1)] = True
            c = chroma[:, sel].mean(axis=1)
            ch[i, s * 12:(s + 1) * 12] = c / (np.linalg.norm(c) + 1e-9)
        sel = (t >= db[i]) & (t < db[i + 1])
        if sel.any():
            mf[i] = mfcc[:, sel].mean(axis=1)

    def z(a):
        return (a - a.mean(axis=0)) / (a.std(axis=0) + 1e-6)

    zc, zm = z(ch), z(mf)
    zc /= np.sqrt(zc.shape[1])
    zm /= np.sqrt(zm.shape[1])
    # chroma carries the melody and chords (what repeats in a hook), MFCC the timbre
    return np.hstack([zc * np.sqrt(0.6), zm * np.sqrt(0.4)])


def _similarity(F: np.ndarray) -> np.ndarray:
    nrm = np.linalg.norm(F, axis=1, keepdims=True) + 1e-9
    G = F / nrm
    return G @ G.T


def _block_sim(S: np.ndarray, L: int) -> np.ndarray:
    """B[i, j] = mean_k S[i+k, j+k] for k < L (valid for i, j <= n - L)."""
    n = S.shape[0]
    m = n - L + 1
    if m <= 0:
        return np.zeros((0, 0))
    B = np.zeros((m, m))
    for k in range(L):
        B += S[k:k + m, k:k + m]
    return B / L


# --------------------------------------------------------------------------- detection

def _groups(B: np.ndarray, L: int, thr: float):
    """Yield (start, [other starts], strength) for each candidate block start."""
    m = B.shape[0]
    for i in range(m):
        row = B[i]
        order = np.argsort(-row)
        taken = [i]
        sims = []
        for j in order:
            if row[j] < thr:
                break
            if all(abs(int(j) - t) >= L for t in taken):
                taken.append(int(j))
                sims.append(float(row[j]))
        if sims:
            yield i, sorted(taken[1:]), float(np.mean(sims))


def find_hooks(x: np.ndarray, sr: int, ta: TrackAnalysis,
               bar_vocal_activity: list[float] | None = None) -> list[Hook]:
    n = ta.n_bars
    if n < 16:
        return []
    S = _similarity(_bar_matrix(x, sr, ta))
    energy = np.asarray(ta.bar_energy_db, dtype=float)[:n]
    voc = np.asarray(bar_vocal_activity, dtype=float)[:n] if bar_vocal_activity else None
    sec_starts = {s.start_bar for s in ta.sections}
    off_diag = S[np.triu_indices(n, 4)]
    base = float(np.median(off_diag))
    hi = float(np.percentile(off_diag, 97))
    e_ref = float(np.percentile(energy, 90))

    cands = []  # (score, L, start, others, strength)
    for L in (16, 8):
        B = _block_sim(S, L)
        if B.size == 0:
            continue
        # adaptive threshold: clearly above typical similarity of unrelated bars
        thr = max(base + 0.55 * (hi - base), 0.0)
        for i, others, strength in _groups(B, L, thr):
            def ok(b):
                return b % 4 == 0 or b in sec_starts
            others = [o for o in others if (o - i) % 4 == 0]
            if not ok(i) or not others:
                continue
            occ = [i] + others
            e = float(np.mean([energy[s:s + L].mean() for s in occ]))
            loud = np.clip(1.0 + (e - e_ref) / 6.0, 0.0, 1.0)      # 0..1, 1 = as loud as the loud part
            rep = min(len(occ), 4) / 4.0
            pos = 1.0 if min(occ) <= 0.4 * n else max(0.5, 1.0 - (min(occ) / n - 0.4))
            fo = min(occ)
            first_bonus = 0.0 if fo >= 8 else (-0.5 if fo < 4 else -0.3)  # bars 0..7 are usually the intro
            vscore = 0.0
            if voc is not None:
                vscore = float(voc[i:i + L].mean())
            lenb = 1.0 if L == 16 else 0.92
            stren = float(np.clip((strength - base) / max(hi - base, 1e-6), 0.0, 1.3))
            score = (0.40 * stren + 0.15 * rep + 0.20 * loud + 0.10 * pos + 0.10 * lenb + first_bonus)
            if voc is not None:
                score += 0.25 * (vscore - 0.5)
            cands.append((score, L, i, others, strength, e))

    cands.sort(key=lambda c: -c[0])
    chosen: list[Hook] = []
    used: list[tuple[int, int]] = []  # claimed spans

    def overlap(a0, a1, b0, b1):
        return max(0, min(a1, b1) - max(a0, b0))

    for score, L, i, others, strength, e in cands:
        spans = [(s, s + L) for s in [i] + others]
        # occurrences that collide with claimed material (more than a quarter of the block) are dropped
        keep = [s for s in [i] + others
                if all(overlap(s, s + L, u0, u1) <= L // 4 for u0, u1 in used)]
        if i not in keep or len(keep) < 2:
            continue
        keep.sort()
        first = keep[0]
        chosen.append(Hook(start_bar=int(first), end_bar=int(first + L), score=round(float(score), 4),
                           repeats=[int(s) for s in keep[1:]],
                           energy_db=round(float(energy[first:first + L].mean()), 2)))
        used.extend((s, s + L) for s in keep)
        if len(chosen) >= MAX_HOOKS:
            break
    chosen.sort(key=lambda h: -h.score)
    return chosen


# --------------------------------------------------------------------------- entry points

def entry_points(ta: TrackAnalysis, hooks: list[Hook]) -> list[tuple[int, str]]:
    n = ta.n_bars
    out: dict[int, str] = {0: "intro"}
    for h in hooks:
        if h.start_bar < n:
            out.setdefault(h.start_bar, "hook")
    for s in ta.sections:
        if s.start_bar <= 0 or s.start_bar >= n:
            continue
        out.setdefault(s.start_bar, "verse" if s.density == "full" else "intro")
        # 4-bar lines inside a long section (relative to the section start)
    for h in hooks:
        # a hook of 16 bars can also be entered halfway (second half of the phrase)
        mid = h.start_bar + (h.end_bar - h.start_bar) // 2
        if h.end_bar - h.start_bar >= 16 and mid < n:
            out.setdefault(mid, "hook-half")
    return sorted(out.items())


# --------------------------------------------------------------------------- cache

def get_hooks(track_path, ta: TrackAnalysis, bar_vocal_activity: list[float] | None = None) -> list[Hook]:
    from . import audio
    from .stems import stems_dir

    tag = "_v" if bar_vocal_activity else ""
    f = stems_dir() / f"{ta.fingerprint}_hooks{tag}.json"
    if f.exists():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if d.get("version") == HOOKS_VERSION:
                return [Hook(**h) for h in d["hooks"]]
        except (ValueError, TypeError, KeyError):
            pass
    x = audio.load(track_path)
    hooks = find_hooks(x, audio.SR, ta, bar_vocal_activity)
    f.write_text(json.dumps({"version": HOOKS_VERSION, "hooks": [asdict(h) for h in hooks]}),
                 encoding="utf-8")
    return hooks
