"""DJ sense audit: plan many sets (no rendering) and count the mistakes a DJ would hear.

The judge (src/mydj/judge.py) listens for level sags, clashes and clicks. This audit reads the
plans instead and checks them against how a DJ thinks:

  fade_exit     A hands over from inside its fade-out, or after its music has ended
  bad_loop      a loop move loops a bar that is not a steady groove (outro, fade, intro, build,
                breakdown, or one hit and silence)
  outro_land    B lands in its own outro
  mid_phrase    A leaves, or B lands, off the 4-bar phrase grid
  fancy_misfit  a showpiece (back and forth, mashup, lyric loop, loops, long blends) on a pair whose
                tempo or key do not fit
  trade_misfit  back and forth on anything but a perfect match
  long_intro    B's long intro plays in a normal or hype set
  fade          share of plain fades

Usage: python tools/dj_audit.py [folders...] [--sets 30] [--size 8] [--seed 5] [--mood normal] [--json f]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent))

FANCY = ("trade", "mashup", "bass_swap", "vocal_over_loop", "lyric_loop", "loop_roll")
LOOPS = ("loop_roll", "roll_drop", "lyric_loop", "bend", "vocal_over_loop", "rewind")
BLENDS = ("blend", "mashup", "filter_swap", "drums_in", "trade", "drum_bridge", "bass_swap")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--sets", type=int, default=30)
    ap.add_argument("--size", type=int, default=8)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--mood", default="normal")
    ap.add_argument("--json", default="")
    ap.add_argument("--keep-order", action="store_true")
    args = ap.parse_args(argv)
    from eval_engine import load_songs

    from mydj import structure
    from mydj.compat import match
    from mydj.livemix import build_live_mix, plan_order
    try:
        from mydj.livemix import SHOWPIECES
    except ImportError:          # an older engine
        SHOWPIECES = ("lyric_loop", "roll_drop", "bend", "vocal_over_loop", "loop_roll", "mashup", "trade",
                      "bass_swap", "drums_in", "acapella_drop", "filter_swap")

    home = Path.home()
    folders = args.folders or [str(home / "Music" / "MyDJ"), str(home / "Downloads" / "Vibe"),
                               str(home / "Downloads" / "YT7th"), str(home / "Downloads" / "MBT")]
    tracks, ctx, _ = load_songs(folders)
    rng = random.Random(args.seed)
    cnt, moves, rows = Counter(), Counter(), []
    good, plays = Counter(), []
    n_tr = 0
    for k in range(args.sets):
        ix = rng.sample(range(len(tracks)), args.size)
        if not args.keep_order:      # the app orders a set before it plays (AI order on by default)
            o = plan_order([tracks[i] for i in ix], [ctx[i] for i in ix], args.mood, log=lambda *_: None)
            ix = [ix[i] for i in o]
        mix = build_live_mix([tracks[i] for i in ix], [ctx[i] for i in ix], args.mood)
        for j, tr in enumerate(mix.transitions):
            p = tr.plan
            ca, cb = ctx[ix[j]], ctx[ix[j + 1]]
            sa, sb = structure.analyse(ca), structure.analyse(cb)
            s, d = int(p.a_start_bar), int(p.b_start_bar)
            if p.technique in BLENDS:
                # A blend starts on a phrase and runs over A's outro (that is how DJs blend), so
                # it is judged where it starts; B is judged where its drop lands.
                d = int(p.extra.get("drop", d))
            fit = match(ca.ta, cb.ta)
            bad = []
            if (sa.fading[min(max(0, s - 1), len(sa.fading) - 1)] if sa.fading else False) or s - 1 > sa.music_end:
                bad.append("fade_exit")
            if p.technique in LOOPS and not sa.can_loop(int(p.a_start_bar) - 1):
                bad.append("bad_loop")
            if sb.label(d) == "outro":
                bad.append("outro_land")
            if not sa.on_phrase(s, 4) or not sb.on_phrase(d, 4):
                bad.append("mid_phrase")
            if not sa.on_phrase(s, 4):
                bad.append("mid_exit")
            if not sb.on_phrase(d, 4):
                bad.append("mid_land")
            if p.technique in FANCY and fit.grade == "poor":
                bad.append("fancy_misfit")
            if p.technique == "trade" and fit.grade != "perfect":
                bad.append("trade_misfit")
            if args.mood != "chill" and sb.label(d) == "intro" and sb.intro_s > structure.LONG_INTRO_S and d < sb.body_start:
                bad.append("long_intro")
            if p.technique == "fade":
                bad.append("fade")
            n_tr += 1
            moves[p.technique] += 1
            plays.append(float(tr.t_start) - float(mix.decks[j].g_start) if j > 0 else float(tr.t_start))
            if p.technique in SHOWPIECES:
                good["showpiece"] += 1
            if any("hands straight into" in r for r in p.reasons):
                good["match_jump"] += 1
            cnt.update(bad)
            rows.append({"a": ca.ta.title, "b": cb.ta.title, "move": p.technique, "fit": fit.grade,
                         "exit": sa.label(s - 1), "land": sb.label(d), "bad": bad})
        print(f"set {k + 1}/{args.sets}: {n_tr} transitions so far", flush=True)
    rep = {"transitions": n_tr, "per_100": {k: round(100 * v / max(1, n_tr), 1) for k, v in sorted(cnt.items())},
           "good_per_100": {k: round(100 * v / max(1, n_tr), 1) for k, v in sorted(good.items())},
           "play_s": round(float(sum(plays) / max(1, len(plays))), 1),
           "moves": dict(moves.most_common()), "mood": args.mood, "seed": args.seed}
    print(json.dumps(rep, indent=1))
    if args.json:
        Path(args.json).write_text(json.dumps({**rep, "rows": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
