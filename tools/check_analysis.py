"""Run the analyser on the synthetic tracks and compare with ground truth.

Usage: uv run python tools/check_analysis.py <folder_with_truth_json>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from mydj.analysis import analyze_file


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "test_tracks")
    truth = json.loads((folder / "truth.json").read_text())
    for name, t in truth.items():
        a = analyze_file(folder / f"{name}.wav", use_cache=False)
        true_bounds = [s["start_bar"] for s in t["sections"]][1:]
        found = [s.start_bar for s in a.sections][1:]
        # Bar index offset between detected downbeats and the truth grid (first downbeat).
        print(f"{name}")
        print(f"  bpm   truth {t['bpm']:>6}  found {a.bpm:>7}  stability {a.beat_stability}")
        print(f"  key   truth {t['key']:>9}  found {a.key} ({a.camelot_str}) conf {a.key_confidence}")
        print(f"  first downbeat {a.downbeats[0]:.3f}s  bars {a.n_bars}  lufs {a.lufs}")
        print(f"  sections truth {true_bounds}")
        print(f"  sections found {found}  levels {[s.level for s in a.sections]}")
        print(f"  density        {[(s.start_bar, s.density, s.harmonic_db) for s in a.sections]}")


if __name__ == "__main__":
    main()
