"""Listening pack: short files of transitions for a person to judge by ear.

For each set it picks songs (by genre family or at random), orders them the way the app does,
plans the mix, then renders every transition with some lead-in and lead-out into one file
(MP3 when ffmpeg is there, WAV otherwise), with a cue sheet saying what each one is and why.

Usage: python tools/listen_pack.py --out DIR [--size 7] [--seed 1] [--pad 14]
Never plays anything: it only writes files.
"""
from __future__ import annotations

import argparse
import random
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent))

SETS = [  # (name, mood, genre families or None for any)
    ("rap", "hype", ("rap",)),
    ("popfolk-turkish-greek", "normal", ("folk",)),
    ("pop-dance", "normal", ("pop", "club")),
    ("whole-library", "normal", None),
    ("chill", "chill", ("chill", "pop", "rock")),
]


def fmt(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--size", type=int, default=7)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--pad", type=float, default=14.0)
    ap.add_argument("--only", default="")
    args = ap.parse_args(argv)
    from eval_engine import load_songs

    from mydj import audio, structure
    from mydj.audio import _ffmpeg
    from mydj.compat import match
    from mydj.genre import FAMILY, auto_genre
    from mydj.livemix import build_live_mix, plan_order
    from mydj.render import SR, render

    home = Path.home()
    folders = [str(home / "Music" / "MyDJ"), str(home / "Downloads" / "Vibe"),
               str(home / "Downloads" / "YT7th"), str(home / "Downloads" / "MBT")]
    tracks, ctx, _ = load_songs(folders)
    genres = [auto_genre(t, c.vm, measure=False) for t, c in zip(tracks, ctx)]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    for name, mood, fams in SETS:
        if args.only and name != args.only:
            continue
        pool = [i for i, g in enumerate(genres) if fams is None or FAMILY.get(g) in fams]
        if len(pool) < 3:
            print(f"{name}: only {len(pool)} songs, skipped")
            continue
        ix = rng.sample(pool, min(args.size, len(pool)))
        o = plan_order([tracks[i] for i in ix], [ctx[i] for i in ix], mood, log=lambda *_: None)
        ix = [ix[i] for i in o]
        mix = build_live_mix([tracks[i] for i in ix], [ctx[i] for i in ix], mood)
        pieces, cues, at = [], [], 0.0
        gap = np.zeros((2, int(1.5 * SR)), np.float32)
        for k, tr in enumerate(mix.transitions):
            w = (max(0.0, tr.t_start - args.pad), tr.t_end + args.pad)
            y = render(mix, w, progress=lambda *_: None)
            ca, cb = ctx[ix[k]], ctx[ix[k + 1]]
            p = tr.plan
            sa, sb = structure.analyse(ca), structure.analyse(cb)
            fit = match(ca.ta, cb.ta, genres[ix[k]], genres[ix[k + 1]])
            mid = at + (tr.t_start - w[0])
            cues.append(f"{k + 1}. at {fmt(mid)} in this file: {p.technique}"
                        f"  |  {ca.ta.title} ({genres[ix[k]]}, {ca.ta.bpm:.0f} BPM, {ca.ta.camelot_str})"
                        f"  ->  {cb.ta.title} ({genres[ix[k + 1]]}, {cb.ta.bpm:.0f} BPM, {cb.ta.camelot_str})\n"
                        f"   {fit.grade} match ({100 * fit.tempo_gap:.1f}% tempo, keys {fit.key_rel}); "
                        f"A leaves its {sa.label(p.a_start_bar + (p.length_bars if p.technique in ('blend', 'mashup', 'filter_swap', 'drums_in', 'trade', 'bass_swap') else 0) - 1)},"
                        f" B lands on its {sb.label(int(p.extra.get('drop', p.b_start_bar)))}\n"
                        + "".join(f"   - {r}\n" for r in p.reasons[:6]))
            pieces += [y, gap]
            at += y.shape[1] / SR + 1.5
        if not pieces:
            continue
        full = np.concatenate(pieces, axis=1)
        wav = out / f"{name}.wav"
        audio.save_wav(wav, full)
        final = wav
        try:
            mp3 = wav.with_suffix(".mp3")
            subprocess.run([_ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-i", str(wav), "-b:a", "192k", str(mp3)],
                           check=True)
            wav.unlink()
            final = mp3
        except Exception as e:  # noqa: BLE001 - keep the WAV
            print(f"  mp3 failed, kept WAV: {e}")
        head = (f"{name}: {mood} set of {len(ix)} songs, {len(mix.transitions)} transitions, "
                f"{fmt(full.shape[1] / SR)} long. Each transition starts {args.pad:.0f} s into its clip.\n"
                "TURN THE VOLUME DOWN before the first listen.\n\n")
        (out / f"{name}.cues.txt").write_text(head + "\n".join(cues), encoding="utf-8")
        print(f"wrote {final} ({fmt(full.shape[1] / SR)})", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
