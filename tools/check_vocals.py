"""Measure vocal overlaps and mid-line cuts in a rendered mix.

The listener complaint this tool turns into numbers: the engine cut singers mid-line and
let two vocals play at once. For every transition it reports:
  - overlap_s: seconds (inside the transition window) where both decks' vocals are audible
  - a_cut_mid_line_s: how much of deck A's current vocal line was cut off by the transition
  - b_enter_mid_line_s: how far into a vocal line deck B's vocals came in
A line only counts as a cut or entry when it is more than 0.4 s from its edge and more
than 0.25 s from a real phrase boundary (a pause of 0.2 s or more inside a long line).

Usage: uv run python tools/check_vocals.py <folder_or_files...> [--keep-order] [--plan v0|v1]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

HOP_S = 0.05            # activity resolution (seconds)
PAD_BEFORE = 2.0        # window starts this long before the transition
PAD_AFTER = 8.0         # and ends this long after it
OVERLAP_FLAG_S = 0.5    # a transition with more overlap than this is flagged
MID_LINE_MIN_S = 0.4    # cut or entry must be at least this far from the line edge
ACTIVE_BELOW_REF_DB = 20.0
NEAR_SILENT_DB = -80.0


def vocal_activity(v: np.ndarray, sr: int, hop_s: float = HOP_S) -> tuple[np.ndarray, np.ndarray]:
    """Times (s, relative to the array start) and a boolean activity flag per hop window.

    A window is active when its RMS is more than 20 dB below the 95th percentile of this
    array's window levels (computed over windows above -80 dBFS). Arrays with no such
    windows are inactive everywhere.
    """
    x = np.asarray(v, dtype=np.float64)
    if x.ndim == 2:
        x = x.mean(axis=0)
    hop_n = max(1, int(round(sr * hop_s)))
    n_win = int(np.ceil(x.size / hop_n))
    times = np.arange(n_win) * (hop_n / sr)
    active = np.zeros(n_win, dtype=bool)
    if n_win == 0:
        return times, active

    padded = np.zeros(n_win * hop_n, dtype=np.float64)
    padded[: x.size] = x
    ms = np.mean(padded.reshape(n_win, hop_n) ** 2, axis=1)
    db = 10.0 * np.log10(np.maximum(ms, 1e-30))

    audible = db > NEAR_SILENT_DB
    if not audible.any():
        return times, active
    ref = float(np.percentile(db[audible], 95))
    active = audible & (db > ref - ACTIVE_BELOW_REF_DB)
    return times, active


PHRASE_TOL_S = 0.25


def _near_phrase(vm, t: float, side: int) -> bool:
    """side 0: t is near a phrase end (A stopping), side 1: near a phrase start (B entering)."""
    return any(abs(pair[side] - t) <= PHRASE_TOL_S for pair in getattr(vm, "phrases", []) or [])


def _line_at(vm, t: float):
    # Imported here so this module (and its tests) load before mydj.vocals is finished.
    from mydj.vocals import line_at

    return line_at(vm, t)


def _active_on_grid(part, act: np.ndarray, grid: np.ndarray, sr: int) -> np.ndarray:
    """Activity of one deck's vocals sampled at global times `grid`."""
    idx = np.round((grid * sr - part.start) / sr / HOP_S).astype(np.int64)
    ok = (idx >= 0) & (idx < act.size)
    out = np.zeros(grid.size, dtype=bool)
    out[ok] = act[idx[ok]]
    return out


def evaluate(parts, transitions, vocal_maps: dict, sr: int = 44100) -> list[dict]:
    """One result dict per transition. `parts` are DeckParts, `vocal_maps` is keyed by deck index."""
    by_index = {p.deck_index: p for p in parts}
    # Reference levels come from each deck's whole vocal array, so a faded-down deck is inactive.
    whole_activity = {idx: vocal_activity(p.vocals, sr)[1] for idx, p in by_index.items()}

    results: list[dict] = []
    for tr in transitions:
        for idx in (tr.a, tr.b):
            if idx not in by_index:
                raise ValueError(f"no DeckParts for deck {idx} (transition at {tr.t_start:.2f}s)")
        pa, pb = by_index[tr.a], by_index[tr.b]

        lo = tr.t_start - PAD_BEFORE
        hi = tr.t_end + PAD_AFTER
        n_grid = int(np.floor((hi - lo) / HOP_S)) + 1
        grid = lo + np.arange(n_grid) * HOP_S
        act_a = _active_on_grid(pa, whole_activity[tr.a], grid, sr)
        act_b = _active_on_grid(pb, whole_activity[tr.b], grid, sr)

        overlap_s = float(np.count_nonzero(act_a & act_b)) * HOP_S

        a_cut = 0.0
        ia = np.flatnonzero(act_a)
        vm_a = vocal_maps.get(tr.a)
        if ia.size and vm_a is not None:
            # A loop after the deck's end repeats earlier audio: map it no later than the stop point.
            tt = min(float(pa.deck.to_track(float(grid[ia[-1]]))), pa.deck.in_end)
            ln = _line_at(vm_a, tt)
            if ln is not None and ln.end - tt > MID_LINE_MIN_S and not _near_phrase(vm_a, tt, 0):
                a_cut = float(ln.end - tt)

        b_enter = 0.0
        ib = np.flatnonzero(act_b)
        vm_b = vocal_maps.get(tr.b)
        if ib.size and vm_b is not None:
            tt = float(pb.deck.to_track(float(grid[ib[0]])))
            ln = _line_at(vm_b, tt)
            if ln is not None and tt - ln.start > MID_LINE_MIN_S and not _near_phrase(vm_b, tt, 1):
                b_enter = float(tt - ln.start)

        results.append({
            "technique": tr.plan.technique,
            "a": tr.a,
            "b": tr.b,
            "t_start": float(tr.t_start),
            "overlap_s": overlap_s,
            "a_cut_mid_line_s": a_cut,
            "b_enter_mid_line_s": b_enter,
        })
    return results


def summarize(results: list[dict]) -> str:
    if not results:
        return "no transitions"
    header = (f"{'#':>3}  {'technique':<18} {'a':>3} {'b':>3} {'t_start':>9} "
              f"{'overlap_s':>10} {'a_cut_s':>8} {'b_enter_s':>10}")
    rule = "-" * len(header)
    lines = [header, rule]
    for i, r in enumerate(results, 1):
        lines.append(
            f"{i:>3}  {str(r['technique'])[:18]:<18} {r['a']:>3} {r['b']:>3} {r['t_start']:>9.2f} "
            f"{r['overlap_s']:>10.2f} {r['a_cut_mid_line_s']:>8.2f} {r['b_enter_mid_line_s']:>10.2f}"
        )
    lines.append(rule)
    total_overlap = sum(r["overlap_s"] for r in results)
    n_overlap = sum(1 for r in results if r["overlap_s"] > OVERLAP_FLAG_S)
    # Each side of a transition counts separately: A cut and B entry are two events.
    n_cuts = sum((r["a_cut_mid_line_s"] > MID_LINE_MIN_S) + (r["b_enter_mid_line_s"] > MID_LINE_MIN_S)
                 for r in results)
    lines.append(f"TOTAL  transitions={len(results)}  overlap_s={total_overlap:.2f}  "
                 f"overlaps>{OVERLAP_FLAG_S:.1f}s={n_overlap}  mid-line cuts={n_cuts}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Measure vocal overlaps and mid-line cuts in a mix.")
    ap.add_argument("--mood", default="normal", help="chill, normal, hype or auto")
    ap.add_argument("paths", nargs="+", help="folders or audio files")
    ap.add_argument("--keep-order", action="store_true", help="do not reorder the tracks")
    ap.add_argument("--plan", choices=("v0", "v1"), default="v1",
                    help="v1: vocal-aware plan (default); v0: the old plan, for a before/after comparison")
    args = ap.parse_args(argv)

    # Imported here so the module imports cleanly while the mydj modules are being rewritten.
    from mydj.analysis import analyze_file
    from mydj.audio import find_audio_files
    from mydj.planner import order_set
    from mydj.render import build_mix, render_parts
    from mydj.vocals import get_vocal_map

    files: list[Path] = []
    for p in args.paths:
        path = Path(p)
        files.extend(find_audio_files(path) if path.is_dir() else [path])
    if not files:
        sys.exit("no audio files found")

    tracks = [analyze_file(f) for f in files]
    if not args.keep_order:
        tracks = [tracks[i] for i in order_set(tracks)]

    mix = build_mix(tracks, stems=(args.plan == "v1"), mood=args.mood,
                    reorder=(args.plan == "v1") and not args.keep_order)
    # Always render with stems so the vocals are real, whichever plan is measured.
    for d in mix.decks:
        d.use_stems = True
    parts = render_parts(mix)
    vocal_maps: dict = {}
    for part in parts:
        if part.deck_index not in vocal_maps:
            vocal_maps[part.deck_index] = get_vocal_map(part.deck.track_path, part.deck.ta)

    print(summarize(evaluate(parts, mix.transitions, vocal_maps)))


if __name__ == "__main__":
    main()
