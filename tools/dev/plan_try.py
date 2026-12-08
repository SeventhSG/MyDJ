"""Plan sets from learned songs and print every move (no rendering).

Usage: python tools/dev/plan_try.py [folders...] [--n 12]
"""
import sys
import time
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, "tools")
from eval_engine import load_songs  # noqa: E402
from mydj.livemix import build_live_mix, plan_order  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
n_max = int(sys.argv[sys.argv.index("--n") + 1]) if "--n" in sys.argv else 12
if "--n" in sys.argv:
    args.remove(str(n_max))
folders = args or [str(__import__("pathlib").Path.home() / "Music")]
tracks, ctx, skipped = load_songs(folders)
print(len(tracks), "songs,", len(skipped), "not learned")
c = Counter()
for mood in ("normal", "hype", "chill"):
    t0 = time.time()
    n = min(len(tracks), n_max)
    order = plan_order(tracks[:n], ctx[:n], mood, log=lambda *_: None)
    t1 = time.time()
    mix = build_live_mix([tracks[i] for i in order], [ctx[i] for i in order], mood)
    print(f"\n== {mood} (order {t1 - t0:.1f}s, plan {time.time() - t1:.1f}s)")
    for tr in mix.transitions:
        p = tr.plan
        c[p.technique] += 1
        print(f"  {mix.decks[tr.a].ta.title[:22]:22} -> {mix.decks[tr.b].ta.title[:22]:22} "
              f"{p.technique:15} {p.score:6.1f} bang={p.extra.get('bang')}")
print(c)
