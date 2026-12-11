"""Exploration: try several moves on each pair, judge every one, keep the numbers.

train.py judges the move the planner picked; this tool also judges the moves it did not pick,
so the move model (src/mydj/movemodel.py) can learn which move suits which pair. For every
random pair it plans the natural move, then forces up to --per other moves that fit, renders
each transition and appends one row per render (features, move, mood, score, notes) to
--out (jsonl, default %LOCALAPPDATA%/MyDJ/explore.jsonl).

Usage: python tools/explore.py [folders...] [--pairs 100] [--per 4] [--seed 100] [--out f.jsonl]
                               [--minutes 60]
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent))

TRY = ("blend", "mashup", "filter_swap", "vocal_over_loop", "loop_roll", "echo_cut", "cut", "fade", "bend",
       "lyric_loop", "roll_drop", "drums_in", "trade", "acapella_drop", "ease", "bass_swap", "filter_out")


def render_judge(mix, SR, render_parts, judge, SYNCED, _beat_tracker):
    tr = mix.transitions[0]
    p = tr.plan
    w = (max(0.0, tr.t_start - 12), tr.t_end + 20)
    parts = render_parts(mix, w)
    by = {q.deck_index: q for q in parts}
    n0, n1 = int(w[0] * SR), int(w[1] * SR)

    def win(q, what):
        y = np.zeros((2, n1 - n0), np.float32)
        srcs = [(q.start, q.vocals)] if what == "vox" else [(q.start, q.instrumental + q.vocals)] + (
            [q.echo] if q.echo else [])
        for at, sig in srcs:
            a, b = max(at, n0), min(at + sig.shape[1], n1)
            if b > a:
                y[:, a - n0:b - n0] += sig[:, a - at:b - at]
        return y

    ya, yb = win(by[0], "all"), win(by[1], "all")
    va, vb = win(by[0], "vox"), win(by[1], "vox")
    off = None
    ia = ya - va
    ov = (int((tr.t_start + 0.5 - w[0]) * SR), int((tr.t_end - 0.5 - w[0]) * SR))
    a_beat_lvl = float(np.sqrt(np.mean(ia[:, ov[0]:ov[1]] ** 2))) if ov[1] > ov[0] else 0.0
    if p.technique in SYNCED and tr.t_end - tr.t_start > 4 and a_beat_lvl > 0.02:
        bt = _beat_tracker()
        ba = np.asarray(bt(ia.mean(0), SR)[0]) + w[0]
        bb = np.asarray(bt(yb.mean(0), SR)[0]) + w[0]
        kb = bb[(bb > tr.t_start + 0.5) & (bb < tr.t_end - 0.5)]
        if len(kb) >= 4 and len(ba):
            off = round(float(np.median([np.min(np.abs(ba - x)) for x in kb])) * 1000, 1)
    return judge.judge(ya, yb, w[0], tr.t_start, tr.t_end, tech=p.technique, t_drop=p.extra.get("t_drop"),
                       va=va, vb=vb, beat_off_ms=off, key_distance=p.key_distance)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--pairs", type=int, default=100)
    ap.add_argument("--per", type=int, default=4)
    ap.add_argument("--seed", type=int, default=100)
    ap.add_argument("--minutes", type=float, default=0.0)
    ap.add_argument("--out", default="")
    ap.add_argument("--try", dest="try_moves", default="",
                    help="comma-separated moves to force (default: all of TRY)")
    args = ap.parse_args(argv)

    from eval_engine import SYNCED, free_gb, load_songs

    from mydj import judge, mood as moodmod, movemodel
    from mydj.analysis import _beat_tracker
    from mydj.livemix import build_live_mix
    from mydj.render import SR, render_parts

    out = Path(args.out) if args.out else Path(os.environ.get("LOCALAPPDATA", ".")) / "MyDJ" / "explore.jsonl"
    folders = args.folders or [str(Path.home() / "Music")]
    tracks, ctx, _ = load_songs(folders)
    print(f"{len(tracks)} songs", flush=True)
    rng = random.Random(args.seed)
    t_stop = time.time() + 60 * args.minutes if args.minutes else None
    n_rows = 0
    for k in range(args.pairs):
        if t_stop and time.time() > t_stop:
            break
        i, j = rng.sample(range(len(tracks)), 2)
        mood_name = rng.choices(("normal", "hype", "chill"), (0.6, 0.25, 0.15))[0]
        pool = [m for m in args.try_moves.split(",") if m] or list(TRY)
        order = [""] + rng.sample(pool, len(pool))
        done: set[str] = set()
        for force in order:
            if len(done) > args.per:
                break
            if force in done:
                continue
            while free_gb() < 2.5:
                time.sleep(20)
            saved = {m: dict(M.base) for m, M in moodmod.MOODS.items()}
            try:
                if force:
                    for M in moodmod.MOODS.values():
                        if M.base.get(force, -99) > -15:      # never wake a move that is switched off
                            M.base[force] = M.base[force] + 30.0
                mix = build_live_mix([tracks[i], tracks[j]], [ctx[i], ctx[j]], mood_name)
            except Exception as e:  # noqa: BLE001
                print(f"  plan failed: {e}", flush=True)
                continue
            finally:
                for m, M in moodmod.MOODS.items():
                    M.base.clear()
                    M.base.update(saved[m])
            if not mix.transitions:
                break
            p = mix.transitions[0].plan
            if p.technique in done or (force and p.technique != force):
                continue
            try:
                v = render_judge(mix, SR, render_parts, judge, SYNCED, _beat_tracker)
                x = movemodel.features(tracks[i], tracks[j], ctx[i].vm, ctx[j].vm, p, mood_name, ctx[i], ctx[j])
            except Exception as e:  # noqa: BLE001
                print(f"  render/judge failed ({p.technique}): {e}", flush=True)
                continue
            done.add(p.technique)
            n_rows += 1
            movemodel.dump(out, {
                "v": movemodel.VERSION, "seed": args.seed, "pair": k, "a": tracks[i].fingerprint,
                "b": tracks[j].fingerprint, "ta": tracks[i].title, "tb": tracks[j].title, "mood": mood_name,
                "move": p.technique, "natural": not force, "x": x, "score": v["score"], "grade": v["grade"],
                "notes": v["notes"][:3], "m": v["m"]})
            print(f"[{k + 1}/{args.pairs}] {mood_name:6} {v['grade']} {v['score']:>3} {p.technique:15}"
                  f"{'*' if not force else ' '} {tracks[i].title[:22]} -> {tracks[j].title[:22]}", flush=True)
    print(f"{n_rows} rows -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
