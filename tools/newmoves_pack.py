"""Listening pack for the new mixing rules (mydj.newmoves): the same handovers of the same sets,
once with the mixing as it is and once with the new rules, each in a file of its own.

    .venv/Scripts/python.exe tools/newmoves_pack.py sets.json --out DIR

sets.json: [{"mood": "hype", "songs": [file names without the ending, in playing order], "at": [6]}]
where "at" lists the handovers to render (0 is the first). Whole sets, because MyDJ picks a move by
what the set has already played. Never plays anything, and leaves the switch and the judge's
memory alone.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent))
FOLDER = Path.home() / "Music" / "MyDJ" / "New Years Eve 2026"


def measure(mix, tr, w, audio_out: Path):
    """Render the window, save it as an MP3, and let the judge hear it."""
    from mydj import audio, judge
    from mydj.livemix import SYNCED
    from mydj.render import SR, limit, render_parts
    from mydj import onnxrt

    n0, n1 = int(w[0] * SR), int(w[1] * SR)
    by = {q.deck_index: q for q in render_parts(mix, w)}

    def win(q, vox: bool):
        y = np.zeros((2, n1 - n0), np.float32)
        srcs = [(q.start, q.vocals)] if vox else [(q.start, q.instrumental + q.vocals)] + ([q.echo] if q.echo else [])
        for at, sig in srcs:
            a, b = max(at, n0), min(at + sig.shape[1], n1)
            if b > a:
                y[:, a - n0:b - n0] += sig[:, a - at:b - at]
        return y

    ya, yb, va, vb = win(by[tr.a], False), win(by[tr.b], False), win(by[tr.a], True), win(by[tr.b], True)
    p, off = tr.plan, None
    if p.technique in SYNCED and tr.t_end - tr.t_start > 4:
        bt = onnxrt.beats
        ba = np.asarray(bt((ya - va).mean(0), SR)[0]) + w[0]
        bb = np.asarray(bt((yb - vb).mean(0), SR)[0]) + w[0]
        kb = bb[(bb > tr.t_start + 0.5) & (bb < tr.t_end - 0.5)]
        if len(kb) >= 4 and len(ba):
            off = round(float(np.median([np.min(np.abs(ba - x)) for x in kb])) * 1000, 1)
    v = judge.judge(ya, yb, w[0], tr.t_start, tr.t_end, tech=p.technique, t_drop=p.extra.get("t_drop"),
                    va=va, vb=vb, beat_off_ms=off, key_distance=p.key_distance)
    wav = audio_out.with_suffix(".wav")
    audio.save_wav(wav, limit(ya + yb))
    subprocess.run([audio._ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-i", str(wav), "-b:a", "192k",
                    str(audio_out)], check=True)
    wav.unlink()
    return v, off


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sets")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pad", type=float, default=15.0)
    args = ap.parse_args()
    from eval_engine import load_songs

    from mydj import audio
    from mydj.livemix import build_live_mix

    sets = json.loads(Path(args.sets).read_text(encoding="utf-8"))
    need = {x for st in sets for x in st["songs"]}
    real = audio.find_audio_files
    audio.find_audio_files = lambda d: [f for f in real(d) if f.stem in need]
    tracks, ctx, _ = load_songs([str(FOLDER)])
    audio.find_audio_files = real
    by = {Path(t.path).stem: (t, c) for t, c in zip(tracks, ctx)}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    lines = ["New mixing against the current one: the same songs, in the same place of the same set.",
             f"Every file starts {args.pad:.0f} s before the handover. TURN THE VOLUME DOWN before the first listen.",
             "Score: MyDJ's own judge, 0 to 100. It hears faults (holes, clashing beats), not taste.", ""]
    n = 0
    for st in sets:
        T, C = zip(*(by[x] for x in st["songs"]))
        got = {}
        for name, env in (("current", "0"), ("new", "1")):
            os.environ["MYDJ_NEW_MOVES"] = env
            got[name] = build_live_mix(list(T), list(C), st["mood"])
        for i in st["at"]:
            n += 1
            ta, tb = T[i], T[i + 1]
            short = lambda t: re.sub(r"[^\w' &-]+", " ", re.sub(r"\(.*?\)|（.*?）", "", Path(t.path).stem)).strip()[:32].strip()
            lines.append(f"{n:02d}. {short(ta)} ({ta.bpm:.0f} BPM, {ta.camelot_str}) into {short(tb)} "
                         f"({tb.bpm:.0f} BPM, {tb.camelot_str}), {st['mood']}")
            for name, mix in got.items():
                tr = mix.transitions[i]
                p = tr.plan
                w = (max(0.0, tr.t_start - args.pad), tr.t_end + args.pad)
                v, off = measure(mix, tr, w, out / f"{n:02d} {short(ta)} to {short(tb)} - {name}.mp3")
                how = [f"{p.technique}, {p.length_bars} bars" if p.length_bars else p.technique, f"{tr.t_end - tr.t_start:.0f} s"]
                how += [w_ for k, w_ in (("bass", "A's bass out on the first beat"),) if p.extra.get(k)]
                how += [r for r in p.reasons if r.startswith(("A thins out to its top end over", "B starts muffled", "A's last beat echoes a few"))]
                lines.append(f"    {name:8}{'; '.join(how)}. Score {v['score']}"
                             + (f", beats {off:.0f} ms apart" if off is not None else "")
                             + (f" ({'; '.join(v['notes'][:3])})" if v["notes"] else ""))
                print(lines[-1], flush=True)
            lines.append("")
    (out / "index.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"{n} pairs in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
