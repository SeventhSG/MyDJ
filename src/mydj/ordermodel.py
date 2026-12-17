"""Estimate the chance of a strong transition before enumerating possible moves."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .compat import match

MODEL = Path(__file__).parent / "data" / "order_ranker.json"
STRONG = 7.0
VERSION = 1


def summary(track, vm, genre, outgoing):
    """Use the beat and vocal analyses already in memory."""
    from .mood import style

    window = slice(-32, None) if outgoing else slice(0, 32)
    level = np.asarray(track.bar_energy_db[window], dtype=float)
    vocals = np.asarray(vm.bar_activity[window] if vm else [], dtype=float)
    return (style(track, vm) == "loose", min(track.n_bars, 128),
            float(np.mean(level > -6)) if level.size else 0.0,
            float(np.mean(vocals)) if vocals.size else 0.0,
            genre.lower() == "hip hop", genre.lower() == "chill")


def features(fit, a, b):
    return (fit.tempo_gap <= 0.08, fit.tempo_k != 1, fit.grade == "perfect",
            fit.grade == "poor", fit.genre_gap == 0, *a, *b)


def predict_row(source, genre, targets):
    """Score only the closest choices for a fast opening or a queue extension."""
    try:
        model = json.loads(MODEL.read_text(encoding="utf-8"))
        if not isinstance(model, dict) or model.get("version") != VERSION:
            return None
        out = summary(source.ta, source.vm, genre, True)
        x = np.asarray([features(match(source.ta, c.ta, genre, g), out, summary(c.ta, c.vm, g, False))
                        for c, g in targets], float)
        logits = x @ np.asarray(model["weights"], float) + float(model["bias"])
        if logits.shape == (len(targets),) and np.isfinite(logits).all():
            return 1 / (1 + np.exp(-np.clip(logits, -30, 30)))
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass
    return None


def shortlist(ctx, genres, base, mood):
    """Return original cost order on unavailable or incompatible weights."""
    candidates = np.argsort(base, axis=1, kind="stable")[:, :8]
    if mood != "normal":
        return candidates, None
    try:
        model = json.loads(MODEL.read_text(encoding="utf-8"))
        if not isinstance(model, dict) or model.get("version") != VERSION:
            return candidates, None
        tracks = [c.ta for c in ctx]
        out = [summary(c.ta, c.vm, g, True) for c, g in zip(ctx, genres)]
        inc = [summary(c.ta, c.vm, g, False) for c, g in zip(ctx, genres)]
        rows = [features(match(tracks[i], tracks[j], genres[i], genres[j]), out[i], inc[j])
                for i, row in enumerate(candidates) for j in row]
        x = np.asarray(rows, dtype=float)
        w = np.asarray(model["weights"], dtype=float)
        if w.shape != (x.shape[1],):
            return candidates, None
        logits = (x @ w + float(model["bias"])).reshape(candidates.shape)
        if not np.isfinite(logits).all():
            return candidates, None
        prob = 1 / (1 + np.exp(-np.clip(logits, -30, 30)))
        # A prediction breaks close calls. It cannot outweigh a large tempo reset.
        costs = np.take_along_axis(base, candidates, axis=1) - 8 * prob
        idx = np.argsort(costs, axis=1, kind="stable")
        return np.take_along_axis(candidates, idx, axis=1), np.take_along_axis(prob, idx, axis=1)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return candidates, None
