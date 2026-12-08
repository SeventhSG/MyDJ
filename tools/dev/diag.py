from pathlib import Path
"""Loudness profile of one planned transition: A, B and the master in 100 ms steps.

Usage: python tools/dev/diag.py "<A title part>" "<B title part>" [mood] [--wav out.wav] [--tech move]
--tech raises that move's score by 50 so it wins wherever it is possible (for testing a move).
"""
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, "tools")
from eval_engine import load_songs  # noqa: E402
from mydj import audio  # noqa: E402
from mydj.livemix import build_live_mix  # noqa: E402
from mydj.render import SR, limit, render_parts  # noqa: E402

import os
# Music folders to search, ";"-separated in MYDJ_FOLDERS; else your Music folder.
FOLDERS = [f for f in os.environ.get("MYDJ_FOLDERS", str(Path.home() / "Music")).split(";") if f]


def find(tracks, part):
    m = [k for k, t in enumerate(tracks) if part.lower() in t.title.lower()]
    if not m:
        raise SystemExit(f"no learned song matches {part!r}")
    return m[0]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    wav = sys.argv[sys.argv.index("--wav") + 1] if "--wav" in sys.argv else None
    if wav:
        args.remove(wav)
    tech = sys.argv[sys.argv.index("--tech") + 1] if "--tech" in sys.argv else None
    if tech:
        args.remove(tech)
        from mydj.mood import MOODS
        for m in MOODS.values():
            m.base[tech] = m.base.get(tech, 0.0) + 50.0
    tracks, ctx, _ = load_songs(FOLDERS)
    i, j = find(tracks, args[0]), find(tracks, args[1])
    mood = args[2] if len(args) > 2 else "normal"
    mix = build_live_mix([tracks[i], tracks[j]], [ctx[i], ctx[j]], mood)
    tr = mix.transitions[0]
    p = tr.plan
    print(f"{tracks[i].title} -> {tracks[j].title}: {p.technique} {p.flavor} score {p.score}")
    for w in p.reasons:
        print("   ", w)
    t_drop = p.extra.get("t_drop")
    print(f"window {tr.t_start:.2f} .. {tr.t_end:.2f}, drop {t_drop}")
    w = (max(0.0, tr.t_start - 6), tr.t_end + 8)
    parts = render_parts(mix, w)
    n0, n1 = int(w[0] * SR), int(w[1] * SR)

    def win(pp):
        y = np.zeros((2, n1 - n0), np.float32)
        for at, sig in [(pp.start, pp.instrumental + pp.vocals)] + ([pp.echo] if pp.echo else []):
            a, b = max(at, n0), min(at + sig.shape[1], n1)
            if b > a:
                y[:, a - n0:b - n0] += sig[:, a - at:b - at]
        return y

    by = {pp.deck_index: pp for pp in parts}
    ya, yb = win(by[0]), win(by[1])
    m = limit(ya + yb)
    hop = int(0.1 * SR)

    def db(y):
        mm = y.mean(0)
        n = len(mm) // hop
        return 20 * np.log10(np.sqrt(np.mean(mm[:n * hop].reshape(n, hop) ** 2, 1)) + 1e-9)

    da, dbb, dm = db(ya), db(yb), db(m)
    ref = np.median(dm[: int(5 / 0.1)])
    for k in range(len(dm)):
        t = w[0] + k * 0.1
        mark = " <drop" if t_drop is not None and abs(t - t_drop) < 0.05 else ""
        mark += " <start" if abs(t - tr.t_start) < 0.05 else ""
        mark += " <end" if abs(t - tr.t_end) < 0.05 else ""
        bar = "#" * int(max(0, dm[k] - ref + 30) / 1.5)
        print(f"{t:8.1f}  A {da[k]:6.1f}  B {dbb[k]:6.1f}  M {dm[k] - ref:6.1f} {bar}{mark}")
    if wav:
        audio.save_wav(wav, m)


main()
