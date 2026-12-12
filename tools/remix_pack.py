"""Remix pack: every build-up, drop and run-back MyDJ plays inside songs, cut into one file per
set for a person to judge by ear, with a cue sheet and a few measurements per moment.

For each moment it renders from 15 s before the build to 15 s after the hit and measures:
  gap      the level of the breath right before the drop (dBFS; should be far under the song)
  squash   how hard the limiter pulls the drop down in its first bar (dB; small is good: a drop
           that the limiter turns down feels smaller, not bigger)
  lift     loudness of the first bar of the drop against the bar before the build (dB)

Usage: python tools/remix_pack.py --out DIR [--size 7] [--seed 1]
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
    ("rap-hype", "hype", ("rap",)),
    ("pop-dance", "normal", ("pop", "club")),
    ("whole-library-hype", "hype", None),
    ("popfolk", "normal", ("folk",)),
]


def fmt(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def db(x: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(x.astype(np.float64) ** 2)) + 1e-9))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--size", type=int, default=7)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only", default="")
    args = ap.parse_args(argv)
    from eval_engine import load_songs

    from mydj import audio
    from mydj import render as R
    from mydj.audio import _ffmpeg
    from mydj.genre import FAMILY, auto_genre
    from mydj.livemix import build_live_mix, plan_order
    from mydj.remix import LABEL

    SR = R.SR
    # Record what the limiter does, so the squash on each drop can be measured.
    seen: dict = {}
    _limit = R.limit

    def limit(x, *a, **k):
        y = _limit(x, *a, **k)
        seen["in"], seen["out"] = x, y
        return y

    R.limit = limit

    home = Path.home()
    folders = [str(home / "Music" / "MyDJ"), str(home / "Downloads" / "Vibe"),
               str(home / "Downloads" / "YT7th"), str(home / "Downloads" / "MBT")]
    tracks, ctx, _ = load_songs(folders)
    genres = [auto_genre(t, c.vm, measure=False) for t, c in zip(tracks, ctx)]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    summary = []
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
        pause = np.zeros((2, int(1.5 * SR)), np.float32)
        n_kind: dict[str, int] = {}
        for k, d in enumerate(mix.decks):
            for hit, kind, t0, style in getattr(d, "remix", []):
                n_kind[kind] = n_kind.get(kind, 0) + 1
                if kind not in ("big_drop", "fake_drop", "run_back"):
                    continue
                w = (max(0.0, t0 - 15.0), hit + 15.0)
                y = R.render(mix, w, progress=lambda *_: None)
                bar = 240.0 / d.ta.bpm
                i_hit = int((hit - w[0]) * SR)
                i_t0 = int((t0 - w[0]) * SR)
                nb = int(bar * SR)
                gap = db(y[:, max(0, i_hit - int(0.1 * SR)):i_hit - int(0.01 * SR)])
                lift = db(y[:, i_hit:i_hit + nb]) - db(y[:, max(0, i_t0 - nb):i_t0])
                gi, go = seen["in"][:, i_hit:i_hit + nb], seen["out"][:, i_hit:i_hit + nb]
                squash = db(gi) - db(go)
                mid = at + 3.15 + (hit - w[0])
                cues.append(f"{len(cues) + 1}. hit at {fmt(mid)} in this file: {LABEL[kind]} ({style} build)  |  {d.ta.title}"
                            f" ({genres[ix[k]]}, {d.ta.bpm:.0f} BPM, {d.ta.camelot_str})\n"
                            f"   build starts {hit - t0:.1f} s before the hit; gap {gap:.0f} dBFS,"
                            f" limiter squash {squash:.1f} dB, lift {lift:+.1f} dB")
                summary.append((name, kind, gap, squash, lift))
                # Clips are separate songs: fade their edges so a clip end never sounds like the DJ
                # cutting, and mark each new clip with a short soft beep.
                listen = y.copy()
                f = int(1.5 * SR)
                listen[:, :f] *= np.linspace(0, 1, f, dtype=np.float32)
                listen[:, -f:] *= np.linspace(1, 0, f, dtype=np.float32)
                tb = np.arange(int(0.15 * SR)) / SR
                beep = (0.05 * np.sin(2 * np.pi * 880 * tb) * np.hanning(len(tb))).astype(np.float32)
                pieces += [pause, np.stack([beep, beep]), pause, listen]
                at += y.shape[1] / SR + 3.15
        styles = [r[3] for d in mix.decks for r in getattr(d, "remix", []) if r[1] in ("big_drop", "fake_drop")]
        print(f"{name}: {mood}, {len(ix)} songs, moments: {n_kind}, build styles: {styles}", flush=True)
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
        head = (f"{name}: {mood} set of {len(ix)} songs. Each clip is ONE song (no transitions): a beep, then 15 s of the song before its build-up, the drop, and 15 s after.\n"
                "TURN THE VOLUME DOWN before the first listen.\n\n")
        (out / f"{name}.cues.txt").write_text(head + "\n".join(cues), encoding="utf-8")
        print(f"  wrote {final} ({fmt(full.shape[1] / SR)})", flush=True)
    if summary:
        a = np.array([s[2:] for s in summary])
        print(f"\n{len(summary)} big moments: gap median {np.median(a[:, 0]):.0f} dBFS,"
              f" squash median {np.median(a[:, 1]):.1f} dB (max {a[:, 1].max():.1f}),"
              f" lift median {np.median(a[:, 2]):+.1f} dB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
