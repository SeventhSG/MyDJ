"""Move pack: every new move (src/mydj/djmoves.py) on real pairs from your library, a few
examples each, one file per move with a cue sheet. Nothing plays: it only writes files.

    .venv/Scripts/python.exe tools/mixlearn/move_pack.py --out mixes/moves-2026-12-13 [--per 3] [--only gate_chop]

For each move it tries random pairs (tempo-matched ones for the moves that need a shared beat),
plans the two-song mix with that move preferred whenever the planner found it possible, and keeps
the pair if the move was really placed. The planner's own gates decide where a move may go; this
tool only breaks the tie in its favour, so what you hear is what the app can do.
"""
from __future__ import annotations

import argparse
import random
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1] / "src"))
from eval_engine import load_songs  # noqa: E402

from mydj import djmoves, djprior, livemix  # noqa: E402
from mydj.compat import key_relation, tempo_gap  # noqa: E402

MOOD = {"drop_swap": "hype", "vocal_throw": "normal", "reverse_in": "normal", "stutter_in": "hype",
        "gate_chop": "hype", "scratch_out": "hype", "freeze_wash": "chill", "ride": "normal",
        "double_drop": "hype", "juggle": "hype"}
NAME = {"drop_swap": "Drop swap", "vocal_throw": "Echo throw", "reverse_in": "Reverse swell",
        "stutter_in": "Stutter in", "gate_chop": "Gate chop", "scratch_out": "Scratch out",
        "freeze_wash": "Reverb freeze", "ride": "Tempo ride", "double_drop": "Double drop", "juggle": "Beat juggle"}


def fmt(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--per", type=int, default=3)
    ap.add_argument("--tries", type=int, default=160)
    ap.add_argument("--pad", type=float, default=10.0)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--only", default="", help="moves, any of MyDJ's (default: the djmoves ones)")
    ap.add_argument("--gap", default="", help="only pairs whose tempo gap is in lo,hi (e.g. 0.04,0.08)")
    ap.add_argument("--mood", default="", help="override the move's mood")
    args = ap.parse_args()

    from mydj import audio
    from mydj.audio import _ffmpeg
    from mydj.genre import auto_genre
    from mydj.judge import judge
    from mydj.render import SR, iter_parts, limit

    def judged(mix, tr, w):
        """Render the window per deck and score it with MyDJ's judge. Returns (mix audio, verdict)."""
        n = int(round((w[1] - w[0]) * SR))
        a0 = int(round(w[0] * SR))
        ys = {tr.a: np.zeros((2, n), np.float32), tr.b: np.zeros((2, n), np.float32)}
        vs = {tr.a: np.zeros((2, n), np.float32), tr.b: np.zeros((2, n), np.float32)}
        rest = np.zeros((2, n), np.float32)
        for part in iter_parts(mix, w, progress=lambda *_: None):
            for at, sig, dst in ((part.start, part.instrumental, "y"), (part.start, part.vocals, "v"),
                                 *(((part.echo[0], part.echo[1], "y"),) if part.echo else ())):
                lo, hi = max(at, a0), min(at + sig.shape[1], a0 + n)
                if hi <= lo:
                    continue
                tgt = (ys if dst == "y" else vs).get(part.deck_index, rest)
                tgt[:, lo - a0:hi - a0] += sig[:, lo - at:hi - at]
        ya, yb = ys[tr.a] + vs[tr.a], ys[tr.b] + vs[tr.b]
        v = judge(ya, yb, w[0], tr.t_start, tr.t_end, tech=tr.plan.technique, t_drop=tr.plan.extra.get("t_drop"),
                  va=vs[tr.a], vb=vs[tr.b], key_distance=tr.plan.key_distance)
        return limit(ya + yb + rest), v

    home = Path.home()
    folders = [str(home / "Music" / "MyDJ"), str(home / "Downloads" / "Vibe")]
    tracks, ctx, _ = load_songs(folders)
    genres = [auto_genre(t, c.vm, measure=False) for t, c in zip(tracks, ctx)]
    n = len(tracks)
    print(f"{n} songs", flush=True)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    want = {"v": None}
    from mydj.genre import FAMILY, _canon

    def neighbour(i: int):
        """A song MyDJ's running order would put after song i: same genre family, then the order's own
        cost (key and tempo, plus what real DJs play next), one of the best six at random."""
        fam = FAMILY.get(_canon(genres[i]))
        title = tracks[i].title.strip().lower()
        pool = [j for j in range(n) if j != i and FAMILY.get(_canon(genres[j])) == fam
                and tracks[j].title.strip().lower() != title]
        if not pool:
            return None
        cost = lambda j: (livemix.HARMONIC_W * djprior.harmonic_cost(tracks[i], tracks[j])
                          - livemix.LEARNED_W * djprior.order_score(tracks[i], tracks[j]))
        best = sorted(pool, key=cost)[:6]
        return rng.choice(best)
    pick0 = djprior.pick

    def pick(cands, seed, **k):
        hit = [p for p in cands if p.technique == want["v"]]
        return max(hit, key=lambda p: p.score) if hit else pick0(cands, seed, **k)

    djprior.pick = pick                                     # type: ignore[assignment]
    summary = []
    moves = args.only.split(",") if args.only else list(djmoves.ALL)
    glo, ghi = (float(x) for x in args.gap.split(",")) if args.gap else (0.0, 9.0)
    for move in moves:
        want["v"] = move
        mood = args.mood or MOOD.get(move, "normal")
        found, used, tries = [], set(), 0
        while len(found) < args.per and tries < args.tries:
            tries += 1
            i = rng.randrange(n)
            j = neighbour(i)
            if j is None or i == j or i in used or j in used:
                continue
            a, b = tracks[i], tracks[j]
            if a.title.strip().lower() == b.title.strip().lower():
                continue                                    # the same song twice in the library
            gap, _ = tempo_gap(a.bpm, b.bpm)
            if move == "gate_chop" and tries % 2 and gap > 0.04:
                continue                                    # half the tries on pairs that lock: the gate swap
            rel, _ = key_relation(a, b)
            if not (glo <= gap <= ghi):
                continue
            if move == "ride" and not (0.04 < gap <= 0.09):
                continue
            if move in ("double_drop", "juggle") and (gap > 0.04 or rel == "clash"):
                continue
            try:
                mix = livemix.build_live_mix([a, b], [ctx[i], ctx[j]], mood, genres=[genres[i], genres[j]])
            except Exception as e:  # noqa: BLE001
                print(f"  {move}: plan failed on {a.title} -> {b.title}: {e}", flush=True)
                continue
            tr = mix.transitions[0]
            if move != "any" and tr.plan.technique != move:
                continue
            used |= {i, j}
            found.append((mix, tr, i, j))
            print(f"  {move}: {a.title} -> {b.title} (try {tries}, {tr.plan.technique})", flush=True)
        if not found:
            print(f"{move}: no pair in {tries} tries", flush=True)
            summary.append(f"{NAME.get(move, move)}: no pair found in {tries} tries")
            continue
        pieces, cues, at, verdicts = [], [], 0.0, []
        gap_s = np.zeros((2, int(1.5 * SR)), np.float32)
        for k, (mix, tr, i, j) in enumerate(found):
            w = (max(0.0, tr.t_start - args.pad), tr.t_end + args.pad)
            try:
                y, v = judged(mix, tr, w)
            except Exception as e:  # noqa: BLE001
                print(f"  render failed: {e}", flush=True)
                continue
            verdicts.append(v["score"])
            print(f"    judge {v['score']} {v['grade']}: {v['verdict']}", flush=True)
            p = tr.plan
            mid = at + (tr.t_start - w[0])
            a, b = tracks[i], tracks[j]
            cues.append(f"{k + 1}. at {fmt(mid)}: {a.title} ({genres[i]}, {a.bpm:.0f} BPM, {a.camelot_str})  ->  "
                        f"{b.title} ({genres[j]}, {b.bpm:.0f} BPM, {b.camelot_str}), {mood}\n"
                        + f"   judge: {v['score']}/100, {v['verdict']}\n"
                        + "".join(f"   - {r}\n" for r in p.reasons[:5]))
            pieces += [y, gap_s]
            at += y.shape[1] / SR + 1.5
        if not pieces:
            continue
        full = np.concatenate(pieces, axis=1)
        stem = f"{djmoves.ALL.index(move) + 1:02d}-{move}" if move in djmoves.ALL else move
        wav = out / f"{stem}.wav"
        audio.save_wav(wav, full)
        try:
            subprocess.run([_ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-i", str(wav), "-b:a", "192k",
                            str(wav.with_suffix(".mp3"))], check=True)
            wav.unlink()
        except Exception as e:  # noqa: BLE001
            print(f"  mp3 failed, kept WAV: {e}")
        (out / f"{stem}.cues.txt").write_text(
            f"{NAME.get(move, move)}: {len(cues)} examples, {fmt(full.shape[1] / SR)}. Each one starts {args.pad:.0f} s "
            "before the move.\nTURN THE VOLUME DOWN before the first listen.\n\n" + "\n".join(cues), encoding="utf-8")
        summary.append(f"{NAME.get(move, move)}: {len(cues)} examples, judge {np.mean(verdicts):.1f} (worst {min(verdicts)})")
        print(f"wrote {stem} ({len(cues)} examples)", flush=True)
    print("\n".join(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
