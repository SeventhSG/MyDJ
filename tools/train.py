"""Training: MyDJ mixes pairs from your library, the judge listens to each transition, and the
verdicts are kept, so the planner learns which moves sound bad where.

Each round picks random pairs of learned songs, plans them like a two-song set, renders the
transition (about 40 s), and judges it (src/mydj/judge.py). Verdicts go to
%LOCALAPPDATA%/MyDJ/judge.jsonl, which the planner reads: a move that keeps scoring low is
picked less, and a pair that went badly with a move avoids it next time.

With --force <move>, every pair is pushed toward that move (to test one move on many songs).
With --wav, each render is saved so you can listen to what the judge heard.

Usage: python tools/train.py [folders...] [--n 20] [--mood normal] [--seed 3] [--force bend]
                             [--wav out_dir] [--no-record] [--json results.json]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--mood", default="normal")
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--force", default="")
    ap.add_argument("--wav", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--no-record", action="store_true")
    args = ap.parse_args(argv)

    from eval_engine import SYNCED, free_gb, load_songs

    from mydj import audio, judge, mood as moodmod
    from mydj.analysis import _beat_tracker
    from mydj.livemix import build_live_mix
    from mydj.render import SR, render_parts

    folders = args.folders or [str(Path.home() / "Music")]
    tracks, ctx, skipped = load_songs(folders)
    print(f"{len(tracks)} songs learned, {len(skipped)} not yet", flush=True)
    if len(tracks) < 2:
        return 1
    if args.force:
        # Push the forced move far above the rest in every mood (it still has to fit the pair).
        for m in moodmod.MOODS.values():
            m.base[args.force] = m.base.get(args.force, 0.0) + 30.0
    rng = random.Random(args.seed)
    out = Path(args.wav) if args.wav else None
    rows = []
    tried = 0
    while len(rows) < args.n and tried < args.n * 6:
        tried += 1
        i, j = rng.sample(range(len(tracks)), 2)
        while free_gb() < 2.5:
            print(f"  waiting for RAM ({free_gb():.1f} GB free)", flush=True)
            time.sleep(20)
        t0 = time.time()
        try:
            mix = build_live_mix([tracks[i], tracks[j]], [ctx[i], ctx[j]], args.mood)
        except Exception as e:  # noqa: BLE001
            print(f"  plan failed {tracks[i].title} -> {tracks[j].title}: {e}", flush=True)
            continue
        tr = mix.transitions[0]
        p = tr.plan
        if args.force and p.technique != args.force:
            continue
        w = (max(0.0, tr.t_start - 12), tr.t_end + 20)
        try:
            parts = render_parts(mix, w)
        except Exception as e:  # noqa: BLE001
            print(f"  render failed: {e}", flush=True)
            continue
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
        ia = ya - va                       # A's beat without its voice (a looped line is not a beat)
        ov = (int((tr.t_start + 0.5 - w[0]) * SR), int((tr.t_end - 0.5 - w[0]) * SR))
        a_beat_lvl = float(np.sqrt(np.mean(ia[:, ov[0]:ov[1]] ** 2))) if ov[1] > ov[0] else 0.0
        if p.technique in SYNCED and tr.t_end - tr.t_start > 4 and a_beat_lvl > 0.02:
            bt = _beat_tracker()
            ba = np.asarray(bt(ia.mean(0), SR)[0]) + w[0]
            bb = np.asarray(bt(yb.mean(0), SR)[0]) + w[0]
            kb = bb[(bb > tr.t_start + 0.5) & (bb < tr.t_end - 0.5)]
            if len(kb) >= 4 and len(ba):
                off = round(float(np.median([np.min(np.abs(ba - x)) for x in kb])) * 1000, 1)
        v = judge.judge(ya, yb, w[0], tr.t_start, tr.t_end, tech=p.technique, t_drop=p.extra.get("t_drop"),
                        va=va, vb=vb, beat_off_ms=off, key_distance=p.key_distance)
        if not args.no_record:
            judge.record(tracks[i].fingerprint, tracks[j].fingerprint, p.technique, args.mood, v)
        row = {"a": tracks[i].title, "b": tracks[j].title, "move": p.technique, "flavor": p.flavor,
               "score": v["score"], "grade": v["grade"], "verdict": v["verdict"], "notes": v["notes"], "m": v["m"],
               "secs": round(time.time() - t0)}
        rows.append(row)
        print(f"[{len(rows)}/{args.n}] {v['grade']} {v['score']:>3}  {p.technique:14} "
              f"{tracks[i].title[:24]} -> {tracks[j].title[:24]}: {v['verdict']}", flush=True)
        if out is not None:
            out.mkdir(parents=True, exist_ok=True)
            from mydj.render import limit

            mst = limit(ya + yb)
            f = int(0.3 * SR)
            r = np.linspace(0, 1, f, dtype=np.float32)
            mst[:, :f] *= r
            mst[:, -f:] *= r[::-1]
            audio.save_wav(out / f"{len(rows):02d}_{v['grade']}{v['score']}_{p.technique}.wav", mst)
        del parts, by, ya, yb, va, vb

    by_move = defaultdict(list)
    for r in rows:
        by_move[r["move"]].append(r["score"])
    print("\nmove             n   mean  worst")
    for mv, s in sorted(by_move.items(), key=lambda x: -np.mean(x[1])):
        print(f"{mv:15} {len(s):2}  {np.mean(s):5.1f}  {min(s):5}")
    allv = [r["score"] for r in rows]
    if allv:
        print(f"all             {len(allv):2}  {np.mean(allv):5.1f}  {min(allv):5}   "
              f"grades: " + " ".join(f"{g}={sum(r['grade'] == g for r in rows)}" for g in "ABCDF"))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
