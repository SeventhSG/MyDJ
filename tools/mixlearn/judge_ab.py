"""Judge A/B: the judge scores the same song pairs with and without what was learned from DJ mixes.

Runs tools/train.py (render each pair's transition, judge it) without recording anything.
    .venv/Scripts/python.exe tools/mixlearn/judge_ab.py [--off] -- [train.py arguments]
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

args = sys.argv[1:]
if "--off" in args:
    args.remove("--off")
    from mydj import compat, djprior, livemix
    djprior.load.cache_clear()
    djprior.load = lambda: None
    djprior.pick = lambda cands, seed, **k: max(cands, key=lambda p: p.score)
    compat.SHORT_EQ = ()
    livemix.HARMONIC_W = 0.0
if args and args[0] == "--":
    args = args[1:]
import train  # noqa: E402

sys.exit(train.main(args + ["--no-record"]))
