"""Generate synthetic test tracks with known tempo, key and section layout.

These are ground truth for checking the analyser and the renderer. They are not music
anyone should listen to for fun.

Usage: uv run python tools/make_test_tracks.py <output_folder>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

SR = 44100
rng = np.random.default_rng(7)

NOTE = {"C": 0, "C#": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


def kick(n: int) -> np.ndarray:
    t = np.arange(n) / SR
    f = 50 + 110 * np.exp(-t / 0.04)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.25)


def snare(n: int) -> np.ndarray:
    t = np.arange(n) / SR
    noise = sosfilt(butter(2, [1500, 7000], "band", fs=SR, output="sos"), rng.standard_normal(n))
    return 0.6 * noise * np.exp(-t / 0.09) + 0.3 * np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.05)


def hat(n: int) -> np.ndarray:
    t = np.arange(n) / SR
    noise = sosfilt(butter(4, 8000, "high", fs=SR, output="sos"), rng.standard_normal(n))
    return 0.35 * noise * np.exp(-t / 0.03)


def tone(freq: float, n: int, kind: str = "sine") -> np.ndarray:
    t = np.arange(n) / SR
    ph = 2 * np.pi * freq * t
    if kind == "saw":
        return 2 * ((freq * t) % 1.0) - 1
    return np.sin(ph)


def make_track(bpm: float, tonic: str, mode: str, layout: list[tuple[str, int]]) -> tuple[np.ndarray, dict]:
    beat = 60.0 / bpm
    total_bars = sum(b for _, b in layout)
    n_total = int((total_bars * 4 + 2) * beat * SR)
    out = np.zeros(n_total)
    root = 36 + NOTE[tonic]  # octave 2: C2 is MIDI 36
    if mode == "minor":
        prog = [(0, [0, 3, 7]), (8, [0, 4, 7]), (3, [0, 4, 7]), (10, [0, 4, 7])]  # i VI III VII
    else:
        prog = [(0, [0, 4, 7]), (7, [0, 4, 7]), (9, [0, 3, 7]), (5, [0, 4, 7])]   # I V vi IV
    scale = [0, 2, 3, 5, 7, 8, 10] if mode == "minor" else [0, 2, 4, 5, 7, 9, 11]

    def put(sig: np.ndarray, start_s: float, gain: float):
        i = int(start_s * SR)
        j = min(n_total, i + len(sig))
        if i < n_total:
            out[i:j] += gain * sig[: j - i]

    bar = 0
    truth = {"bpm": bpm, "key": f"{tonic} {mode}", "sections": []}
    for name, nb in layout:
        truth["sections"].append({"name": name, "start_bar": bar, "end_bar": bar + nb})
        for b in range(bar, bar + nb):
            t0 = b * 4 * beat
            chord_root, chord = prog[(b // 2) % 4]
            drums = name in ("intro", "main", "outro")
            full = name == "main"
            for k in range(4):
                tb = t0 + k * beat
                if drums:
                    put(kick(int(0.4 * SR)), tb, 0.9)
                    put(hat(int(0.1 * SR)), tb + beat / 2, 0.5)
                    if k in (1, 3):
                        put(snare(int(0.25 * SR)), tb, 0.5)
                if full:
                    # Off-beat bass, house style.
                    n = int(beat / 2 * SR)
                    bsig = tone(hz(root - 12 + chord_root), n, "saw") * env(n, 0.005, 0.12)
                    put(sosfilt(butter(2, 400, "low", fs=SR, output="sos"), bsig), tb + beat / 2, 0.45)
                    # Arpeggio on 16ths for melodic content.
                    for s in range(4):
                        deg = scale[(k * 4 + s + b) % 7]
                        n2 = int(beat / 4 * SR)
                        put(tone(hz(root + 24 + deg), n2) * env(n2, 0.002, 0.08), tb + s * beat / 4, 0.12)
            if name in ("main", "break"):
                n = int(4 * beat * SR)
                pad = sum(tone(hz(root + 12 + chord_root + iv), n) for iv in chord)
                put(pad * env(n, 0.3, 6.0), t0, 0.08 if full else 0.15)
        bar += nb
    out /= np.max(np.abs(out)) + 1e-9
    out *= 0.89
    stereo = np.stack([out, out])
    return stereo.astype(np.float32), truth


TRACKS = {
    "t1_124_Amin": (124, "A", "minor", [("intro", 16), ("main", 32), ("break", 8), ("main", 16), ("outro", 16)]),
    "t2_128_Cmaj": (128, "C", "major", [("intro", 16), ("main", 24), ("break", 8), ("main", 24), ("outro", 16)]),
    "t3_126_Emin": (126, "E", "minor", [("intro", 8), ("main", 32), ("break", 16), ("main", 16), ("outro", 8)]),
    "t4_90_F#min": (90, "F#", "minor", [("intro", 8), ("main", 24), ("break", 8), ("main", 16), ("outro", 8)]),
}


def main() -> None:
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "test_tracks")
    out_dir.mkdir(parents=True, exist_ok=True)
    truth_all = {}
    for name, (bpm, tonic, mode, layout) in TRACKS.items():
        x, truth = make_track(bpm, tonic, mode, layout)
        sf.write(str(out_dir / f"{name}.wav"), x.T, SR, subtype="PCM_16")
        truth_all[name] = truth
        print(f"wrote {name}.wav  {x.shape[1] / SR:.1f}s")
    (out_dir / "truth.json").write_text(json.dumps(truth_all, indent=1))


if __name__ == "__main__":
    main()
