"""Learn songs ahead of time: beat grid, key, sections, vocal stem, vocal map and hooks.

Resumable: songs already learned are skipped in a fraction of a second. One bad file never
stops the rest.

Usage: python tools/learn.py <folder or file>... [--limit N]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--limit", type=int, default=0, help="learn at most this many songs per folder")
    args = ap.parse_args(argv)

    from mydj.analysis import analyze_file
    from mydj.audio import find_audio_files
    from mydj.planner_vocal import load_context

    files: list[Path] = []
    for p in args.paths:
        q = Path(p)
        found = [q] if q.is_file() else find_audio_files(q)
        files += found[: args.limit] if args.limit else found
    t_all = time.time()
    ok = 0
    for i, f in enumerate(files, 1):
        t0 = time.time()
        try:
            ta = analyze_file(f)
            load_context(ta)
            ok += 1
            print(f"[{i}/{len(files)}] {ta.title}: {ta.bpm:.1f} BPM {ta.camelot_str} ({time.time() - t0:.0f}s)", flush=True)
        except Exception as e:  # noqa: BLE001 - keep going
            print(f"[{i}/{len(files)}] FAILED {f.name}: {e}", flush=True)
    print(f"learned {ok} of {len(files)} in {time.time() - t_all:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
