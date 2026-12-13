"""The move model: a learned guess of how well a move will sound for a pair of songs.

tools/explore.py tries several moves on many pairs from the library, the judge scores every
render (src/mydj/judge.py), and tools/fit_model.py fits a gradient-boosted tree model from the
pair's numbers (tempo, key, how loud and how sung each side is around the cut, drums, the move
and its shape) to that score. The planner asks it about every candidate and moves a candidate's
score by a bounded amount (at most CAP points), so the hand-written rules still decide what is
allowed and the model only tips the choice between moves that fit.

No model file, an old one, or any error: the planner carries on without it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

VERSION = 2
CAP = 6.0                 # most a prediction can move a candidate's score
GAIN = 0.4                # planner points per judge point above or below the pair's median
MIN_ROWS = 150            # fewer training rows than this: the model is not used

MOVES = ("blend", "mashup", "filter_swap", "vocal_over_loop", "loop_roll", "echo_cut", "cut", "fade",
         "bend", "lyric_loop", "roll_drop", "drums_in", "trade", "acapella_drop", "drum_bridge",
         "echo_out", "scratch_in", "spinback", "brake", "ease", "bass_swap", "filter_out")
# Version 1 rows used this list (with rewind at 13); fit_model converts them.
MOVES_V1 = ("blend", "mashup", "filter_swap", "vocal_over_loop", "loop_roll", "echo_cut", "cut", "fade",
            "bend", "lyric_loop", "roll_drop", "drums_in", "trade", "rewind", "acapella_drop", "drum_bridge",
            "echo_out", "scratch_in", "spinback", "brake")
SECTION = {"intro": 0, "verse": 1, "pre": 2, "chorus": 3, "drop": 4, "breakdown": 5, "bridge": 6, "outro": 7}
FIT = {"perfect": 0, "good": 1, "poor": 2}
KEYREL = {"same": 0, "relative": 1, "adjacent": 2, "boost": 3, "diagonal": 4, "unknown": 5, "clash": 6}
MOODS = ("chill", "normal", "hype")
LABELS = {"intro": 0, "verse": 1, "hook": 2}

NAMES = ["move", "mood", "bpm_a", "bpm_b", "tempo_gap", "tempo_ratio", "stretch", "key_distance", "length_bars",
         "a_e_last", "a_e_min", "a_e_prev4", "a_bass_last", "a_vox_last", "a_drums_last",
         "b_e_land", "b_e_after", "b_e_lead", "b_bass_land", "b_vox_land", "b_vox_lead", "b_drums_land",
         "b_jump", "entry", "acapella", "a_vox_end_gap", "b_vox_on_gap", "a_vox_fade", "a_pos", "b_pos",
         "drop_bang",
         # v2: what a DJ knows about the two songs
         "fit", "key_rel", "tempo_gap_rel", "genre_gap", "a_exit_section", "b_land_section", "a_exit_phrase",
         "b_land_phrase", "a_loopable", "a_fading", "b_intro_s"]
V1_LEN = 31


def _at(xs, i, default=-30.0) -> float:
    xs = list(xs) if xs is not None else []
    return float(xs[i]) if 0 <= i < len(xs) else default


def _mean(xs, i0, i1, default=-30.0) -> float:
    xs = list(xs) if xs is not None else []
    v = xs[max(0, i0):max(0, i1)]
    return float(np.mean(v)) if len(v) else default


def exit_landing(p) -> tuple[int, int]:
    """A's bar where it hands over, and B's bar where it lands, for any move."""
    s, d = int(p.a_start_bar), int(p.b_start_bar)
    if p.technique in ("blend", "mashup", "filter_swap", "drums_in", "trade", "drum_bridge"):
        s += int(p.length_bars)
        d += int(round(p.length_bars / max(0.25, float(p.tempo_ratio) or 1.0)))
    d = int(p.extra.get("drop", d)) if isinstance(p.extra.get("drop", d), (int, np.integer)) else d
    return s, d


def dj_features(ca, cb, s: int, d: int, technique: str) -> list[float]:
    """The v2 numbers: structure at the exit and the landing, and how well the songs fit."""
    from . import structure
    from .compat import match
    from .genre import auto_genre

    sa, sb = structure.analyse(ca), structure.analyse(cb)
    try:
        ga, gb = auto_genre(ca.ta, ca.vm, measure=False), auto_genre(cb.ta, cb.vm, measure=False)
    except Exception:  # noqa: BLE001
        ga = gb = ""
    m = match(ca.ta, cb.ta, ga, gb)
    nA = len(sa.labels)
    return [float(FIT[m.grade]), float(KEYREL.get(m.key_rel, 5)), float(m.tempo_gap), float(m.genre_gap),
            float(SECTION.get(sa.label(s - 1), 1)), float(SECTION.get(sb.label(d), 1)),
            float(sa.phrase_pos(s)), float(sb.phrase_pos(d)),
            float(sa.can_loop(s - 1)), float(sa.fading[min(max(0, s - 1), nA - 1)] if nA else 0.0),
            float(sb.intro_s)]


def features(ta, tb, vmA, vmB, p, mood_name: str, ca=None, cb=None) -> list[float]:
    from .livemix import _drum_bars
    from .planner_vocal import TrackContext

    s, d = exit_landing(p)
    da, db_ = _drum_bars(ta), _drum_bars(tb)
    act_a = getattr(vmA, "bar_activity", None)
    act_b = getattr(vmB, "bar_activity", None)
    t_exit = _at(ta.downbeats, s, ta.duration)
    t_land = _at(tb.downbeats, d, 0.0)
    e_land = _mean(tb.bar_energy_db, d, d + 1)
    e_lead = _mean(tb.bar_energy_db, d - 2, d)
    a_last = _mean(ta.bar_energy_db, s - 2, s)
    return [
        float(MOVES.index(p.technique)) if p.technique in MOVES else -1.0,
        float(MOODS.index(mood_name)) if mood_name in MOODS else 1.0,
        float(ta.bpm), float(tb.bpm),
        abs(math.log(max(1.0, tb.bpm) / max(1.0, ta.bpm))),
        float(p.tempo_ratio or 1.0), float(p.stretch_pct), float(p.key_distance), float(p.length_bars),
        a_last, min(_at(ta.bar_energy_db, s - 1), _at(ta.bar_energy_db, s - 2)), _mean(ta.bar_energy_db, s - 4, s),
        _at(ta.bar_bass_db, s - 1), _at(act_a, s - 1, 0.0), _at(da, s - 1, -30.0) if da is not None else -30.0,
        e_land, _mean(tb.bar_energy_db, d, d + 3), e_lead,
        _at(tb.bar_bass_db, d), _at(act_b, d, 0.0), _at(act_b, d - 1, 0.0),
        _at(db_, d, -30.0) if db_ is not None else -30.0,
        e_land - a_last,
        float(LABELS.get(p.entry_label, 0)), float(bool(p.acapella)),
        (t_exit - p.a_vox_end) if p.a_vox_end is not None else 30.0,
        (p.b_vox_on - t_land) if p.b_vox_on is not None else 30.0,
        float(p.a_vox_fade),
        s / max(1, ta.n_bars), d / max(1, tb.n_bars),
        float(bool(p.extra.get("bang"))),
    ] + dj_features(ca or TrackContext(ta, vmA), cb or TrackContext(tb, vmB), s, d, p.technique)


def model_path() -> Path:
    import os

    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "move_model.pkl"


_CACHE: dict = {"mtime": None, "model": None}


def _load():
    try:
        f = model_path()
        if not f.exists():
            return None
        mt = f.stat().st_mtime
        if _CACHE["mtime"] != mt:
            import pickle

            with open(f, "rb") as fh:
                blob = pickle.load(fh)
            ok = blob.get("version") == VERSION and blob.get("names") == NAMES and blob.get("rows", 0) >= MIN_ROWS
            _CACHE.update(mtime=mt, model=blob if ok else None)
        return _CACHE["model"]
    except Exception:  # noqa: BLE001
        return None


def adjust(cands, ta, tb, vmA, vmB, mood_name: str, ca=None, cb=None) -> None:
    """Tip each candidate by what the model expects the judge to say, relative to the others."""
    blob = _load()
    if blob is None or len(cands) < 2:
        return
    known = [p for p in cands if p.technique in MOVES]     # a newer move it never saw: no advice
    if len(known) < 2:
        return
    X = np.asarray([features(ta, tb, vmA, vmB, p, mood_name, ca, cb) for p in known], float)
    pred = blob["model"].predict(X)
    mid = float(np.median(pred))
    for p, y in zip(known, pred):
        delta = float(np.clip(GAIN * (y - mid), -CAP, CAP))
        if abs(delta) >= 0.05:
            p.score += delta
            p.extra["predicted"] = round(float(y), 1)
            if abs(delta) >= 1.0:
                p.reasons.append(f"the move model expects {y:.0f}/100 for this move on these two songs")


def info() -> dict:
    blob = _load()
    return {} if blob is None else {k: blob.get(k) for k in ("rows", "cv_mae", "base_mae", "trained")}


def dump(rows_path: Path, row: dict) -> None:
    with open(rows_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
