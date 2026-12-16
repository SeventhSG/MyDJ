"""Recompute key confidence for songs already analysed, without re-analysing them.

Key confidence used to be the gap to the runner-up key, which is usually the relative major or
minor and mixes cleanly anyway, so many clear keys read as a guess and the planner treated those
pairs as "key unknown". It is now the gap to the best clashing key (keys.harmonic_confidence).
This rewrites only `key_confidence` in each cached analysis, and only when the detected key is
the same as the stored one (it is the same algorithm, so it should be). Safe to stop and rerun.

Usage: python tools/refresh_key_confidence.py [--limit N]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from mydj import audio  # noqa: E402
from mydj.analysis import cache_dir  # noqa: E402
from mydj.keys import detect_key  # noqa: E402

# Entries already refreshed, kept beside the cache: TrackAnalysis rejects unknown fields, so a
# marker inside the entry would make the engine re-analyse the song.
DONE_FILE = cache_dir() / "key_confidence_v2.done"   # not .json: tools glob the analyses as *.json
done = set(json.loads(DONE_FILE.read_text(encoding="utf-8"))) if DONE_FILE.exists() else set()

ap = argparse.ArgumentParser()
ap.add_argument("--limit", type=int, default=0)
args = ap.parse_args()

files = sorted(cache_dir().glob("*.json"))
changed = skipped = failed = 0
t0 = time.time()
for f in files:
    if args.limit and changed + skipped >= args.limit:
        break
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        failed += 1
        continue
    if f.stem in done or not d.get("path") or not Path(d["path"]).exists():
        continue
    try:
        x = audio.load(d["path"])
        pc, mode, conf = detect_key(audio.to_mono(x), audio.SR)
    except Exception as e:  # one bad file must not stop the library
        print(f"failed: {Path(d['path']).name}: {e}", file=sys.stderr)
        failed += 1
        continue
    if pc != d.get("key_pc") or mode != d.get("key_mode"):
        skipped += 1     # a different key would change more than confidence: leave it for a re-analysis
        continue
    old = d.get("key_confidence")
    d["key_confidence"] = round(conf, 3)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, f)
    done.add(f.stem)
    changed += 1
    if changed % 10 == 0:
        DONE_FILE.write_text(json.dumps(sorted(done)), encoding="utf-8")
    if changed % 25 == 0:
        print(f"{changed} refreshed ({time.time() - t0:.0f} s), last {old} -> {d['key_confidence']}", flush=True)
DONE_FILE.write_text(json.dumps(sorted(done)), encoding="utf-8")
print(f"refreshed {changed}, different key (left alone) {skipped}, failed {failed}, {time.time() - t0:.0f} s")
