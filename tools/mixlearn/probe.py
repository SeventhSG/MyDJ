"""Before/after probe: plan small sets from your library with and without what was learned from
real DJ mixes (no rendering, nothing plays), and count what a listener would notice.

    .venv/Scripts/python.exe tools/mixlearn/probe.py [folders...] [--sets 4] [--sizes 12,16]

Per set: key clashes and big tempo jumps between neighbours (running order), number of
different moves, the share of the most used move, back-to-back repeats, soft handovers.
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))
from common import progress  # noqa: E402
from eval_engine import load_songs  # noqa: E402

from mydj import djprior, livemix  # noqa: E402
from mydj.compat import key_relation, tempo_gap  # noqa: E402

SOFT = ("ease", "filter_out", "fade")


def set_off() -> None:
    """MyDJ as it was before: no priors, plain best move, old order for big sets."""
    djprior.load.cache_clear()
    djprior.load = lambda: None  # type: ignore[assignment]
    djprior.pick = lambda cands, seed, **k: max(cands, key=lambda p: p.score)  # type: ignore[assignment]
    livemix.HARMONIC_W = 0.0
    from mydj.planner import order_set
    livemix._order_big = lambda n, step, pos_cost, **k: order_set(_CUR)  # type: ignore[assignment]


_CUR: list = []


ORDER_ONLY = False
PLAYS: list[float] = []      # seconds each song plays, landing to landing


def run(tracks, ctx, mood: str) -> dict:
    global _CUR
    _CUR = tracks
    order = livemix.plan_order(tracks, ctx, mood, log=lambda *_: None)
    T = [tracks[i] for i in order]
    if ORDER_ONLY:
        moves = ["-"] * (len(T) - 1)
    else:
        mix = livemix.build_live_mix(T, [ctx[i] for i in order], mood)
        moves = [tr.plan.technique for tr in mix.transitions]
        drops = [float(tr.plan.extra.get("t_drop", tr.t_end)) for tr in mix.transitions]
        PLAYS.extend(float(y - x) for x, y in zip(drops, drops[1:]))
    clash = big_tempo = 0
    for a, b in zip(T, T[1:]):
        rel, _ = key_relation(a, b)
        gap, _ = tempo_gap(a.bpm, b.bpm)
        clash += rel == "clash"
        big_tempo += gap > 0.08
    c = Counter(moves)
    return {"pairs": len(T) - 1, "clash": clash, "tempo_jump": big_tempo, "distinct": len(c),
            "top_share": max(c.values()) / len(moves), "repeat": sum(x == y for x, y in zip(moves, moves[1:])),
            "soft": sum(m in SOFT for m in moves), "moves": c}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--sets", type=int, default=4)
    ap.add_argument("--sizes", default="12,16")
    ap.add_argument("--off", action="store_true", help="measure MyDJ without the learned priors")
    ap.add_argument("--moods", default="normal,hype")
    ap.add_argument("--order-only", action="store_true", help="only the running order (fast)")
    ap.add_argument("--hw", type=float, default=None, help="HARMONIC_W to try")
    ap.add_argument("--lw", type=float, default=None, help="LEARNED_W to try")
    args = ap.parse_args()
    global ORDER_ONLY
    ORDER_ONLY = args.order_only
    if args.hw is not None:
        livemix.HARMONIC_W = args.hw
    if args.lw is not None:
        livemix.LEARNED_W = args.lw
    if args.off:
        set_off()
    folders = args.folders or [str(Path.home() / "Music" / "MyDJ"), str(Path.home() / "Downloads" / "Vibe")]
    sizes = [int(s) for s in args.sizes.split(",")]
    moods = args.moods.split(",")
    jobs = [(k, n, m) for k in range(args.sets) for n in sizes for m in moods]
    # Load only the songs the sets use (all 374 at once held about 2 GB). The draw is over the
    # folder listing, the same list load_songs walks, so the sets match earlier runs.
    from mydj import audio
    files = [f for d in folders for f in audio.find_audio_files(Path(d))]
    need = sorted({i for k, n, _ in jobs for i in random.Random(1000 + 17 * k + n).sample(range(len(files)), min(n, len(files)))})
    import eval_engine
    real_find = audio.find_audio_files
    audio.find_audio_files = lambda d: [f for f in real_find(d) if f in {files[i] for i in need}]
    tracks_l, ctx_l, skipped = load_songs(folders)
    audio.find_audio_files = real_find
    by_path = {Path(t.path).resolve(): (t, c) for t, c in zip(tracks_l, ctx_l)}
    print(f"{len(by_path)} songs loaded for the sets, {len(skipped)} not analysed")
    tot = Counter()
    allm = Counter()
    t0 = time.time()
    with progress("test: probe sets", len(jobs), stage="test") as bar:
        for k, n, mood in jobs:
            rng = random.Random(1000 + 17 * k + n)
            ix = rng.sample(range(len(files)), min(n, len(files)))
            got = [by_path[files[i].resolve()] for i in ix if files[i].resolve() in by_path]
            r = run([g[0] for g in got], [g[1] for g in got], mood)
            for key in ("pairs", "clash", "tempo_jump", "distinct", "repeat", "soft"):
                tot[key] += r[key]
            tot["top_share"] += r["top_share"]
            allm.update(r["moves"])
            bar.step(note=f"set {k} size {n} {mood}: {r['distinct']} moves, {r['clash']} clashes")
    j = len(jobs)
    print(f"\n{'OFF (before)' if args.off else 'ON (learned)'}: {j} sets, {tot['pairs']} handovers, {time.time() - t0:.0f}s")
    print(f"  key clashes next to each other  {tot['clash']:4d}  ({100 * tot['clash'] / tot['pairs']:.1f}% of pairs)")
    print(f"  tempo jumps over 8%            {tot['tempo_jump']:4d}  ({100 * tot['tempo_jump'] / tot['pairs']:.1f}%)")
    print(f"  different moves per set        {tot['distinct'] / j:5.1f}")
    print(f"  most used move's share         {100 * tot['top_share'] / j:5.1f}%")
    print(f"  same move back to back         {tot['repeat']:4d}")
    print(f"  soft handovers                 {tot['soft']:4d}  ({100 * tot['soft'] / tot['pairs']:.1f}%)")
    print("  moves:", dict(allm.most_common()))
    if PLAYS:
        import statistics as _S
        q = _S.quantiles(PLAYS, n=4)
        print(f"  play length (s)                p25 {q[0]:.0f}  p50 {q[1]:.0f}  p75 {q[2]:.0f}")


if __name__ == "__main__":
    main()
