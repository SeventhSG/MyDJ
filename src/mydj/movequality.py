"""V3 adds pair-specific risk estimates to the detailed V2 candidate model."""
from functools import lru_cache
import json
from pathlib import Path

import numpy as np

MODEL = Path(__file__).parent / "data" / "move_quality.json"


def features(a, b):
    from .compat import match
    fit = match(a, b)
    row = [1, fit.tempo_gap, fit.tempo_k != 1, fit.key_rel == "clash", fit.grade == "perfect"]
    for t, region in ((a, slice(-24, None)), (b, slice(0, 24))):
        row.extend([min(1, t.beat_stability * 10), t.bpm / 150, min(t.n_bars / 100, 2)])
        for values in (t.bar_energy_db, t.bar_bass_db):
            v = np.asarray(values[region])
            row.extend([float(np.mean(v < -8)), float(np.mean(v > -3))] if v.size else [0, 0])
    return np.asarray(row, float)


@lru_cache(maxsize=1)
def load():
    try:
        data = json.loads(MODEL.read_text(encoding="utf-8"))
        if data.get("version") == 3:
            return data["weights"]
    except (OSError, ValueError, AttributeError, KeyError):
        pass
    return {}


def adjust(candidates, a, b):
    weights = load()
    if not weights:
        return
    x = features(a, b)
    scores = {move: float(x @ weights[move]) for move in {p.technique for p in candidates} if move in weights}
    for p in candidates:
        score = scores.get(p.technique)
        if score is not None and np.isfinite(score):
            p.extra["quality_v3"] = round(max(0, min(100, score)), 1)
            p.score += max(-3, min(2, (score - 85) / 6))


# Moves where both songs' melodic parts sound together for more than a moment.
KEY_LAYERED = ("blend", "ride", "trade", "bass_swap", "mashup", "filter_swap", "vocal_over_loop", "juggle")


def judge_plan(verdict, plan):
    """Include structural problems that loudness alone misses."""
    from .genre import genre_gap

    notes = []
    tech, kd = plan.technique, int(getattr(plan, "key_distance", 0) or 0)
    stretch, ratio = float(getattr(plan, "stretch_pct", 0) or 0), getattr(plan, "tempo_ratio", 1)
    if plan.extra.get("partial_verse"):
        notes.append((8, "The handover interrupts a verse"))
    # Loudness alone passed 41 of 66 transitions Ozan voted down as B or better (2026-12-17).
    # These are the musical faults his comments name.
    if getattr(plan, "score", 0) <= -99:
        notes.append((15, "No clean exit was found: A fades out on its own"))
    if plan.extra.get("fit") == "poor":
        notes.append((12 if tech in ("mashup", "double_drop", "trade") else 8,
                      "The two songs have a weak tempo or key match"))
    if tech in (*KEY_LAYERED, "drums_in") and kd >= 3:
        from .tastemodel import on
        short = tech in ("blend", "filter_swap") and plan.length_bars <= 4 and stretch <= 4.0 and on()
        notes.append((3 if short else 6 + 4 * (kd - 2), "Both melodies play together in keys that clash"))
    if stretch > 4.0:
        notes.append((3 * (stretch - 4.0), f"The tempo is stretched {stretch:.1f}%, past what a DJ would"))
    # Faults Ozan heard that scored 96 and 100 (2026-12-31).
    muted = float(plan.extra.get("voice_wait") or 0.0)
    if muted > 0.3:
        notes.append((min(40.0, 8 + 14 * (muted - 0.3)), f"B drops without its singer: the voice is held back {muted:.1f} s"))
    for pat in plan.extra.get("rolls") or ():
        jump = max((max(x, y) / min(x, y) for x, y in zip(pat, pat[1:]) if min(x, y) > 0), default=1.0)
        if jump > 2.1:
            notes.append((8, "The roll jumps: its repeats do not shorten evenly"))
            break
    if tech == "filter_echo" and plan.extra.get("fit") in ("good", "perfect") and genre_gap(*(plan.extra.get("switch") or ("", ""))) != 2:
        notes.append((40, "A silence between two songs that match: the music should have kept going"))
    if ratio not in (1, 1.0) and tech in KEY_LAYERED:
        notes.append((6, "Half or double time under both beats"))
    sw = plan.extra.get("switch")
    if sw and len(sw) == 2:
        gap = genre_gap(*sw)
        if gap == 2:
            notes.append((12, f"The set jumps from {sw[0]} to {sw[1]}, styles far apart"))
        elif gap == 1:
            notes.append((3, f"The set changes from {sw[0]} to {sw[1]}"))
    if not notes or verdict.get("score") is None:
        return verdict
    score = int(round(max(0, verdict["score"] - sum(cost for cost, _ in notes))))
    grade = next(g for cutoff, g in [(90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F")] if score >= cutoff)
    return {**verdict, "score": score, "grade": grade, "verdict": notes[0][1] if not verdict["notes"] else verdict["verdict"],
            "notes": [text for _, text in notes] + verdict["notes"]}
