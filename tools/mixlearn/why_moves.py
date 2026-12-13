"""Why did each move win? Plan probe sets and print, per handover, the winner, the runners-up and
the pair's fit, then a tally of what the winners beat and by how much.

    .venv/Scripts/python.exe tools/mixlearn/why_moves.py [--sets 2] [--size 16] [--mood normal]
"""
from __future__ import annotations

import argparse
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE), str(HERE.parents[1] / "src")]
from eval_engine import load_songs  # noqa: E402

from mydj import audio, livemix  # noqa: E402
from mydj.compat import match  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", type=int, default=2)
    ap.add_argument("--size", type=int, default=16)
    ap.add_argument("--mood", default="normal")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    folders = [str(Path.home() / "Music" / "MyDJ"), str(Path.home() / "Downloads" / "Vibe")]
    files = [f for d in folders for f in audio.find_audio_files(Path(d))]
    sets = [random.Random(1000 + 17 * k + args.size).sample(range(len(files)), args.size) for k in range(args.sets)]
    need = {files[i] for s in sets for i in s}
    real = audio.find_audio_files
    audio.find_audio_files = lambda d: [f for f in real(d) if f in need]
    tl, cl, _ = load_songs(folders)
    audio.find_audio_files = real
    by = {Path(t.path).resolve(): (t, c) for t, c in zip(tl, cl)}
    won = Counter()
    beat = defaultdict(Counter)
    margins = defaultdict(list)
    grades = defaultdict(Counter)
    for ix in sets:
        got = [by[files[i].resolve()] for i in ix]
        tr, cx = [g[0] for g in got], [g[1] for g in got]
        order = livemix.plan_order(tr, cx, args.mood, log=lambda *_: None)
        T, C = [tr[i] for i in order], [cx[i] for i in order]
        livemix.DEBUG_CANDS = []
        mix = livemix.build_live_mix(T, C, args.mood)
        dbg = livemix.DEBUG_CANDS
        livemix.DEBUG_CANDS = None
        # DEBUG_CANDS also collects retries; the last list per handover is the one used. Match by winner.
        for k, t in enumerate(mix.transitions):
            p = t.plan
            g = match(T[k], T[k + 1]).grade
            lists = [L for L in dbg if L and any(c is p for c in L)]
            L = lists[-1] if lists else []
            others = [c for c in L if c.technique != p.technique]
            best_other = max(others, key=lambda c: c.score) if others else None
            won[p.technique] += 1
            grades[p.technique][g] += 1
            if best_other is not None:
                beat[p.technique][best_other.technique] += 1
                margins[p.technique].append(p.score - best_other.score)
            if not args.quiet:
                alt = ", ".join(f"{c.technique} {c.score:.1f}" for c in sorted(others, key=lambda c: -c.score)[:3])
                print(f"{g:7} {p.technique:14} {p.score:6.1f} | next: {alt}")
    print("\nwinner: count, fit grades, median margin over the best other move, what it beat most")
    for m, n in won.most_common():
        ms = sorted(margins[m])
        med = ms[len(ms) // 2] if ms else float("nan")
        print(f"  {m:14} {n:3}  {dict(grades[m])}  margin {med:5.1f}  beat {dict(beat[m].most_common(3))}")


if __name__ == "__main__":
    main()
