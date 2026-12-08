"""Objective checks on a rendered transition, so quality is measured rather than assumed.

For the first transition between two tracks it reports:
  - beat alignment: offset between A's and B's kick onsets during the overlap (ms)
  - B's tempo after the ramp back to its own tempo
  - bass overlap: time both decks have audible low end at once
  - clicks: largest sample-to-sample jump in the master compared with the material
  - master peak and loudness

Usage: uv run python tools/check_mix.py <track A> <track B>
"""

from __future__ import annotations

import sys

import numpy as np
import pyloudnorm
from scipy.signal import butter, sosfiltfilt

from mydj.analysis import analyze_file
from mydj.render import SR, _apply_automation, _deck_audio, build_mix, render


def main() -> None:
    a, b = analyze_file(sys.argv[1]), analyze_file(sys.argv[2])
    mix = build_mix([a, b])
    tr = mix.transitions[0]
    print(f"plan: {tr.plan.technique} {tr.plan.length_bars} bars, overlap {tr.t_start:.2f}s to {tr.t_end:.2f}s")

    decks = []
    for d in mix.decks:
        start, y = _deck_audio(d)
        y_raw = y.copy()
        y, _ = _apply_automation(d, start, y)
        decks.append((start, y_raw, y))

    # Beat alignment: run the beat tracker on each rendered deck (before EQ automation).
    from mydj.analysis import _beat_tracker
    (sa, ya, _), (sb, yb, _) = decks[0], decks[1]
    ba = np.asarray(_beat_tracker()(ya.mean(axis=0), SR)[0]) + sa / SR
    bb = np.asarray(_beat_tracker()(yb.mean(axis=0), SR)[0]) + sb / SR
    for name, lo, hi in (("overlap", tr.t_start + 1, tr.t_end - 1),
                         ("ramp", tr.t_end, tr.t_end + 15),
                         ("after ramp", tr.t_end + 20, tr.t_end + 40)):
        kb = bb[(bb > lo) & (bb < hi)]
        if len(kb) > 4:
            msg = f"B {name}: {60 / np.median(np.diff(kb)):.2f} BPM"
            if name == "overlap":
                d = np.array([ba[np.argmin(np.abs(ba - t))] - t for t in kb])
                msg += (f", offset to A's beats: mean {np.mean(d) * 1000:+.1f} ms, "
                        f"mean abs {np.mean(np.abs(d)) * 1000:.1f} ms, worst {np.max(np.abs(d)) * 1000:.1f} ms "
                        f"(beat model resolution is 20 ms)")
            print(msg)
    print(f"A {a.bpm:.2f} BPM, B native {b.bpm:.2f} BPM")

    # Bass overlap: both decks' low band above -30 dBFS at the same time.
    lp = butter(4, 150, "low", fs=SR, output="sos")

    def low_rms(start, y, t):
        i = int(t * SR) - start
        if i < 0 or i + 2048 > y.shape[1]:
            return -120.0
        seg = sosfiltfilt(lp, y[:, i:i + 2048].mean(axis=0))
        return 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-9)

    ts = np.arange(tr.t_start, tr.t_end, 0.05)
    both = sum(1 for t in ts if low_rms(decks[0][0], decks[0][2], t) > -30 and low_rms(decks[1][0], decks[1][2], t) > -30)
    print(f"bass overlap: {both * 0.05:.2f}s of {tr.t_end - tr.t_start:.1f}s overlap with both basslines audible")

    window = (tr.t_start - 30, tr.t_end + 45)
    m = render(mix, window, progress=lambda *_: None)
    dm = np.abs(np.diff(m, axis=1)).max(axis=0)
    jumps = dm.max()
    print(f"largest jump at {window[0] + int(np.argmax(dm)) / SR:.3f}s on the global timeline")
    # A click is a jump the decks themselves do not explain: compare against the sum of
    # each automated deck's own jump at the same moment.
    t_j = window[0] + int(np.argmax(dm)) / SR
    explained = 0.0
    for start, _, y in decks:
        i = int(round(t_j * SR)) - start
        if 0 <= i < y.shape[1] - 1:
            explained += np.abs(np.diff(y[:, i - 2:i + 3], axis=1)).max()
    print(f"clicks: largest master sample jump {jumps:.3f}, decks' own jumps there add up to {explained:.3f}")
    print(f"master: peak {20 * np.log10(np.abs(m).max()):.2f} dBFS, "
          f"loudness {pyloudnorm.Meter(SR).integrated_loudness(m.T.astype(np.float64)):.1f} LUFS")


if __name__ == "__main__":
    main()
