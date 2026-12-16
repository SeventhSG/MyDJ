"""Musical key detection and Camelot-wheel compatibility."""

from __future__ import annotations

import librosa
import numpy as np

PITCH_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

# Two classic key profiles; averaging their correlations is more robust than either alone.
_KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
_TP_MAJOR = np.array([0.748, 0.060, 0.488, 0.082, 0.670, 0.460, 0.096, 0.715, 0.104, 0.366, 0.057, 0.400])
_TP_MINOR = np.array([0.712, 0.084, 0.474, 0.618, 0.049, 0.460, 0.105, 0.747, 0.404, 0.067, 0.133, 0.330])


def _zscore(v: np.ndarray) -> np.ndarray:
    return (v - v.mean()) / (v.std() + 1e-9)


def _scores(chroma_profile: np.ndarray) -> np.ndarray:
    """Return a (24,) score array: 12 major keys then 12 minor keys."""
    c = _zscore(chroma_profile)
    out = np.zeros(24)
    for profiles in ((_KK_MAJOR, _KK_MINOR), (_TP_MAJOR, _TP_MINOR)):
        for mode, prof in enumerate(profiles):
            z = _zscore(prof)
            for tonic in range(12):
                out[mode * 12 + tonic] += float(np.dot(c, np.roll(z, tonic))) / 12.0
    return out / 2.0


def detect_key(mono: np.ndarray, sr: int) -> tuple[int, str, float]:
    """Return (pitch_class, mode, confidence). Mode is 'major' or 'minor'.

    Confidence is the gap between the best key score and the best score of a key that would
    clash with it (two or more Camelot steps away); see harmonic_confidence.
    """
    # 11 kHz is plenty: the chroma below reads notes from C3 up five octaves (about 4 kHz).
    # Half the rate and a coarser hop make the harmonic split about 4x faster.
    y = librosa.resample(mono, orig_sr=sr, target_sr=11025)
    y = librosa.effects.harmonic(y, margin=2.0, n_fft=1024, hop_length=512)
    # Start at C3 (130 Hz): kick drums and sub-bass sit below that, leak into the low
    # bins and say nothing reliable about the key. Bass harmonics above C3 still count.
    chroma = librosa.feature.chroma_cqt(
        y=y, sr=11025, hop_length=4096, bins_per_octave=36,
        fmin=librosa.note_to_hz("C3"), n_octaves=5,
    )
    # Weight frames by their energy so quiet passages and silence count for less.
    weights = chroma.sum(axis=0)
    profile = (chroma * weights).sum(axis=1)
    if profile.sum() <= 0:
        return 0, "major", 0.0
    scores = _scores(profile)
    best = int(np.argmax(scores))
    return best % 12, ("major" if best < 12 else "minor"), harmonic_confidence(scores, best)


def harmonic_confidence(scores: np.ndarray, best: int) -> float:
    """How far the best key stands above the best key that would clash with it.

    The runner-up is usually the relative major or minor or a fifth away: the same Camelot
    number or a neighbour, which mixes cleanly either way. Measuring against that runner-up
    called many clear keys a guess; for mixing, only a doubt about a clashing key matters."""
    def cam(i: int) -> tuple[int, str]:
        return camelot(i % 12, "major" if i < 12 else "minor")
    rival = max((float(scores[i]) for i in range(24) if camelot_distance(cam(best), cam(i)) >= 2), default=0.0)
    return float(scores[best]) - rival


def key_name(pc: int, mode: str) -> str:
    return f"{PITCH_NAMES[pc]} {'minor' if mode == 'minor' else 'major'}"


def camelot(pc: int, mode: str) -> tuple[int, str]:
    """Camelot code as (number 1-12, letter 'A' minor or 'B' major)."""
    if mode == "major":
        n = (7 * pc + 8) % 12
        letter = "B"
    else:
        n = (7 * pc + 5) % 12
        letter = "A"
    return (12 if n == 0 else n), letter


def camelot_str(pc: int, mode: str) -> str:
    n, letter = camelot(pc, mode)
    return f"{n}{letter}"


def camelot_distance(a: tuple[int, str], b: tuple[int, str]) -> int:
    """0 = same key, 1 = adjacent or relative (safe), 2 = workable, 3+ = likely clash."""
    diff = abs(a[0] - b[0]) % 12
    diff = min(diff, 12 - diff)
    return diff if a[1] == b[1] else diff + 1
