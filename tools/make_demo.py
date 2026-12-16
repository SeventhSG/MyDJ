"""Make a browser demo plan from your own library, with no rendering and no audio.

Plans a short set from songs that are already analysed and have been played before (so stems
and vocal maps exist), measures their detailed waves, and writes the timeline for the dev demo
(`npm run dev` in a plain browser). The file holds your song paths, so it is git-ignored.

Usage: python tools/make_demo.py [songs, default 5] [--out app/src/lib/demo/demo.local.json]
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from mydj import finewave  # noqa: E402
from mydj.analysis import analyze_file, cache_dir  # noqa: E402
from mydj.livemix import build_live_mix, plan_order  # noqa: E402
from mydj.planner_vocal import load_context  # noqa: E402
from mydj.serve import timeline  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("songs", nargs="?", type=int, default=5)
ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "app/src/lib/demo/demo.local.json"))
args = ap.parse_args()

played = {p.name.split(".")[0] for pat in ("*.wave*.npy",) for p in cache_dir().glob(pat)}
paths = []
for f in cache_dir().glob("*.json"):
    if f.stem in played:
        try:
            p = json.loads(f.read_text(encoding="utf-8")).get("path")
        except (OSError, ValueError):
            continue
        if p and Path(p).exists():
            paths.append(p)
paths = sorted(paths)[: args.songs]
if len(paths) < 2:
    sys.exit("Play a set in MyDJ first: the demo needs at least two songs it has already learned.")
tracks = [analyze_file(p) for p in paths]
for p in paths:
    finewave._measure(p, finewave._path_for(p))
ctx = [load_context(t) for t in tracks]
idx = plan_order(tracks, ctx, "normal", log=lambda *_: None)
tracks, ctx = [tracks[i] for i in idx], [ctx[i] for i in idx]
t0 = time.time()
mix = build_live_mix(tracks, ctx, "normal", reuse={})
tl = timeline(mix, {t.path: c for t, c in zip(tracks, ctx)})
fine = {f"{d.ta.path}|{tl['decks'][i]['wave_key']}": finewave.for_deck(d.ta.path, d.in_start, d.in_end, d.to_global)
        for i, d in enumerate(mix.decks)}
out = Path(args.out)
out.write_text(json.dumps({"timeline": tl, "files": [t.path for t in tracks], "fine": fine}), encoding="utf-8")
print(f"{len(tl['decks'])} decks planned in {time.time() - t0:.1f} s, {out.stat().st_size // 1024} KB -> {out}")
