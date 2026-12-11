"""Measure the genre clues of every learned song and, when faster-whisper is installed, the
language sung in it. Results are cached next to the stems ({fingerprint}_genre.json), which
src/mydj/genre.py reads. Safe to run again: songs already done are skipped.

Usage: python tools/learn_genres.py [folders...] [--no-lang] [--redo]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent))


def detect_lang(model, ta, vm) -> tuple[str, float]:
    import librosa
    import soundfile as sf

    from mydj.stems import vocals_path

    v, sr = sf.read(str(vocals_path(ta.path)), dtype="float32", always_2d=True)
    v = librosa.resample(v.mean(1), orig_sr=sr, target_sr=16000)
    # The 30 s with the most singing in them.
    act = np.asarray(vm.bar_activity, float)
    db = np.asarray(ta.downbeats, float)
    best, t0 = -1.0, 0.0
    for b in range(len(act)):
        e = int(np.searchsorted(db, db[b] + 30.0))
        sc = float(act[b:e].sum())
        if sc > best:
            best, t0 = sc, float(db[b])
    clip = v[int(t0 * 16000):int((t0 + 30.0) * 16000)]
    lang, prob, _ = model.detect_language(audio=clip)
    return lang, float(prob)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--no-lang", action="store_true")
    ap.add_argument("--redo", action="store_true")
    args = ap.parse_args(argv)
    from eval_engine import load_songs

    from mydj import genre

    home = Path.home()
    folders = args.folders or [str(home / "Music" / "MyDJ"), str(home / "Downloads" / "Vibe"),
                               str(home / "Downloads" / "YT7th"), str(home / "Downloads" / "MBT")]
    tracks, ctx, _ = load_songs(folders)
    model = None
    if not args.no_lang:
        try:
            from faster_whisper import WhisperModel
            try:
                model = WhisperModel("small", device="cuda", compute_type="float16")
                model.detect_language(audio=np.zeros(16000, np.float32))     # CUDA libraries really load
            except Exception:  # noqa: BLE001
                model = WhisperModel("small", device="cpu", compute_type="int8")
        except ImportError:
            print("faster-whisper not installed: titles only for language")
    t0 = time.time()
    counts = Counter()
    for i, c in enumerate(ctx):
        ta = c.ta
        if args.redo:
            genre._memo.pop(ta.fingerprint, None)
            p = genre._cache_path(ta.fingerprint)
            if p.exists():
                p.unlink()
        d = genre.features(ta, c.vm)
        if model is not None and "lang" not in d:
            try:
                lang, prob = detect_lang(model, ta, c.vm)
                d["lang_prob"] = round(prob, 3)
                if prob >= 0.5:
                    d["lang"] = lang
                genre._cache_path(ta.fingerprint).write_text(json.dumps(d), encoding="utf-8")
            except Exception as e:  # noqa: BLE001
                print("  lang failed:", ta.title, e)
        g = genre.describe(ta, c.vm)
        counts[g["genre"]] += 1
        print(f"[{i + 1}/{len(ctx)}] {g['genre']:13s} {g['style']:6s} {d.get('lang', '-'):3s} "
              f"on{d.get('vox_onsets', 0):5.2f} pk{d.get('vox_peak', 0):5.3f} cen{d.get('centroid_khz', 0):5.2f} "
              f"kick{d.get('kick_on_beat', 0):5.2f}  {ta.title[:50]}", flush=True)
    print(dict(counts), f"{time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
