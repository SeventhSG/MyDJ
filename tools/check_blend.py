"""Measure how gradual each transition is, so "it sounds like a plain cut" becomes a number.

For every transition it renders the two decks separately and tracks B's share of the
combined loudness over time (0.25 s windows). Reported per transition:
  - handover_s: time for B's share to go from 10% to 90%. A cut is under about 1 s;
    a DJ blend is usually 8 s or more.
  - both_s: time with both decks within 10 dB of each other (both clearly audible).

Usage: uv run python tools/check_blend.py <folder> [--plan v0|v1]
"""

from __future__ import annotations

import argparse
import sys

import numpy as np

WIN = 0.25


def _rms_db(y: np.ndarray, start: int, sr: int, t0: float, n: int) -> np.ndarray:
    out = np.full(n, -120.0)
    hop = int(WIN * sr)
    for k in range(n):
        i = int((t0 + k * WIN) * sr) - start
        if i < 0 or i + hop > y.shape[1]:
            continue
        seg = y[:, i:i + hop]
        out[k] = 10 * np.log10(np.mean(seg ** 2) + 1e-12)
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--mood", default="normal", help="chill, normal, hype or auto")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--plan", choices=("v0", "v1"), default="v1")
    args = ap.parse_args()

    from mydj import audio
    from mydj.analysis import analyze_file
    from mydj.planner import order_set
    from mydj.render import SR, build_mix, render_parts

    files = []
    for p in args.paths:
        files.extend(audio.find_audio_files(p))
    tracks = [analyze_file(f) for f in files]
    tracks = [tracks[i] for i in order_set(tracks)]
    mix = build_mix(tracks, stems=(args.plan == "v1"), mood=args.mood,
                    reorder=(args.plan == "v1") and True)
    print(f"{'#':>2}  {'technique':14s} {'handover_s':>10} {'both_s':>7}  from -> to")
    hand_all = []
    for i, tr in enumerate(mix.transitions, 1):
        t0, t1 = tr.t_start - 20, tr.t_end + 25
        parts = {p.deck_index: p for p in render_parts(mix, (t0, t1)) if p.deck_index in (tr.a, tr.b)}
        n = int((t1 - t0) / WIN)
        pa, pb = parts[tr.a], parts[tr.b]
        ea = _rms_db(pa.instrumental + pa.vocals + (0 if pa.echo is None else 0), pa.start, SR, t0, n)
        eb = _rms_db(pb.instrumental + pb.vocals, pb.start, SR, t0, n)
        la, lb = 10 ** (ea / 10), 10 ** (eb / 10)
        share = lb / (la + lb + 1e-12)
        # Smooth over 1 s so single drum hits do not decide it.
        padded = np.concatenate([np.full(2, share[0]), share, np.full(2, share[-1])])
        share = np.convolve(padded, np.ones(4) / 4, mode="valid")[:len(share)]
        k10 = int(np.argmax(share > 0.1))
        above = np.nonzero(share[k10:] > 0.9)[0]
        k90 = k10 + int(above[0]) if len(above) else len(share)
        hand = max(0.0, (k90 - k10) * WIN)
        both = float(np.sum((np.abs(ea - eb) < 10) & (ea > -60) & (eb > -60)) * WIN)
        hand_all.append(hand)
        p = tr.plan
        name = p.technique + (f"/{p.flavor}" if getattr(p, "flavor", "") else "")
        print(f"{i:>2}  {name:14s} {hand:10.1f} {both:7.1f}  {mix.decks[tr.a].ta.title[:18]} -> {mix.decks[tr.b].ta.title[:18]}")
    print(f"median handover {np.median(hand_all):.1f}s, transitions under 2 s (cut-like): "
          f"{sum(h < 2 for h in hand_all)}/{len(hand_all)}")


if __name__ == "__main__":
    main()
