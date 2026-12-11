"""Bring exploration rows from move model v1 to v2 without rendering again.

v1 rows hold 31 numbers per judged transition. v2 adds what a DJ knows about the pair (fit,
key relation, structure at the exit and the landing). The exit and landing bars are recovered
from the stored positions (a_pos, b_pos), and the new numbers are computed from the songs.
Rows of moves that no longer exist (rewind) are dropped. v2 rows get their DJ numbers
recomputed, so a change to the fit or structure rules reaches the training data.

Usage: python tools/upgrade_rows.py in.jsonl [in2.jsonl ...] --out out.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rows", nargs="+")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    from eval_engine import load_songs

    from mydj import movemodel as mm

    home = Path.home()
    folders = [str(home / "Music" / "MyDJ"), str(home / "Downloads" / "Vibe"),
               str(home / "Downloads" / "YT7th"), str(home / "Downloads" / "MBT")]
    tracks, ctx, _ = load_songs(folders)
    by_fp = {c.ta.fingerprint: c for c in ctx}
    kept = dropped = missing = 0
    with open(args.out, "w", encoding="utf-8") as out:
        for path in args.rows:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                if r.get("v") == mm.VERSION and len(r["x"]) == len(mm.NAMES):
                    r["x"] = r["x"][:mm.V1_LEN]          # recompute the DJ numbers with today's rules
                    table = mm.MOVES
                elif r.get("v") == 1 and len(r["x"]) == mm.V1_LEN:
                    table = mm.MOVES_V1
                else:
                    continue
                name = table[int(r["x"][0])] if 0 <= int(r["x"][0]) < len(table) else ""
                if name not in mm.MOVES:
                    dropped += 1
                    continue
                ca, cb = by_fp.get(r["a"]), by_fp.get(r["b"])
                if ca is None or cb is None:
                    missing += 1
                    continue
                x = list(r["x"])
                x[0] = float(mm.MOVES.index(name))
                s = int(round(x[28] * max(1, ca.ta.n_bars)))
                d = int(round(x[29] * max(1, cb.ta.n_bars)))
                x += mm.dj_features(ca, cb, s, d, name)
                r.update(v=mm.VERSION, x=x, upgraded=True)
                out.write(json.dumps(r, ensure_ascii=False) + "\n")
                kept += 1
    print(f"kept {kept}, dropped {dropped} (moves that are gone), {missing} with songs not found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
