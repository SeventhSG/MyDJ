"""Step 4 of learning from real DJ mixes: turn the measured mixes into what MyDJ uses.

Reads %LOCALAPPDATA%/MyDJ/mixlearn/mixes/*.json and writes src/mydj/data/dj_priors.json:

  order model   which song a real DJ plays next. For every track in a mix, the track that
                really came next is the positive and every other track of the same set is a
                negative; a logistic model on tempo relation, key relation and energy step
                learns what DJs pick. Grouped cross-validation by mix reports how often the real
                next track ranks in the top 3 of its set, against chance.
  per family    (club, rap, pop, folk, chill) the share of each kind of transition, overlap
                length, play length, key relations and tempo steps of real handovers.

    .venv/Scripts/python.exe -I tools/mixlearn/learn.py
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))
from common import ROOT, progress  # noqa: E402

OUT = HERE.parents[1] / "src" / "mydj" / "data" / "dj_priors.json"
KEYRELS = ("same", "relative", "adjacent", "boost", "diagonal", "clash", "unknown")
# Mined transition class -> MyDJ move family.
FAMILY_OF = {"blend": "long", "bass_swap": "long", "short_blend": "quick", "cut": "drop", "drop_swap": "drop",
             "loop": "loop", "loop_drop": "loop", "filter_out": "soft", "ease": "soft"}
FEATS = ["tempo_gap", "tempo_close", "half_double", *[f"key_{k}" for k in KEYRELS[:-1]], "key_unknown",
         "energy_up", "energy_down", "abs_energy"]


class _T:
    def __init__(self, t: dict):
        from mydj.keys import camelot
        self.camelot, self.key_confidence = camelot(t["pc"], t["mode"]), t["key_conf"]


def pair_features(ta: dict, tb: dict, za: float, zb: float) -> list[float]:
    """Same features MyDJ computes for two songs of a playlist (see mydj.djprior)."""
    from mydj.compat import key_relation, tempo_gap

    if ta["bpm"] and tb["bpm"]:
        gap, k = tempo_gap(ta["bpm"], tb["bpm"])
    else:
        gap, k = 0.1, 1.0
    rel, _ = key_relation(_T(ta), _T(tb))
    de = zb - za
    return [min(gap, 0.3), float(gap <= 0.04), float(k != 1.0), *[float(rel == r) for r in KEYRELS],
            max(de, 0.0), max(-de, 0.0), abs(de)]


def intensity(tracks: list[dict]) -> np.ndarray:
    """Within-set energy rank as a z-score: loudness plus bass share (DJs level-match, so
    only the order matters). MyDJ uses its own track_energy, also z-scored within the set."""
    v = np.array([t["e"] + 0.5 * t.get("low", 0.0) for t in tracks], dtype=float)
    return (v - v.mean()) / (v.std() + 1e-9)


def quantiles(xs, qs=(10, 25, 50, 75, 90)) -> dict:
    xs = [x for x in xs if x is not None]
    if not xs:
        return {}
    return {f"p{q}": round(float(np.percentile(xs, q)), 3) for q in qs}


def main() -> None:
    from sklearn.linear_model import LogisticRegression

    files = sorted((ROOT / "mixes").glob("*.json"))
    mixes = [json.loads(f.read_text(encoding="utf-8")) for f in files if not f.name.startswith("sc_test")]
    mixes = [m for m in mixes if len(m["tracks"]) >= 4]
    with progress("learn: build pairs", len(mixes), stage="learn") as bar:
        X, y, g, fam_of_row = [], [], [], []
        for mi, m in enumerate(mixes):
            tr = m["tracks"]
            z = intensity(tr)
            for i in range(len(tr) - 1):
                for j in range(len(tr)):
                    if j == i:
                        continue
                    X.append(pair_features(tr[i], tr[j], z[i], z[j]))
                    y.append(int(j == i + 1))
                    g.append(mi)
                    fam_of_row.append(m["family"])
            bar.step()
    X, y, g = np.array(X), np.array(y), np.array(g)

    # Grouped cross-validation: train on some mixes, rank the next track in the others.
    def top3(model, ids) -> tuple[float, float]:
        hits, chance = [], []
        for mi in ids:
            tr = mixes[mi]["tracks"]
            z = intensity(tr)
            for i in range(len(tr) - 1):
                cand = [j for j in range(len(tr)) if j != i]
                s = model.decision_function(np.array([pair_features(tr[i], tr[j], z[i], z[j]) for j in cand]))
                rank = int((s > s[cand.index(i + 1)]).sum())
                hits.append(rank < 3)
                chance.append(min(1.0, 3 / len(cand)))
        return float(np.mean(hits)), float(np.mean(chance))

    rng = np.random.default_rng(7)
    ids = rng.permutation(len(mixes))
    folds = np.array_split(ids, 5)
    cv = []
    with progress("learn: cross-validate", len(folds), stage="learn") as bar:
        for k, test in enumerate(folds):
            tr_mask = ~np.isin(g, test)
            mdl = LogisticRegression(C=0.5, class_weight="balanced", max_iter=2000).fit(X[tr_mask], y[tr_mask])
            cv.append(top3(mdl, test))
            bar.step()
    final = LogisticRegression(C=0.5, class_weight="balanced", max_iter=2000).fit(X, y)

    # Per family stats from the measured transitions.
    fams: dict[str, dict] = {}
    by = defaultdict(list)
    for m in mixes:
        for t in m["transitions"]:
            by[m["family"]].append((m, t))
    for fam, rows in by.items():
        cls = Counter(FAMILY_OF[t["cls"]] for _, t in rows)
        n = sum(cls.values())
        conf = [t for _, t in rows if t["key_rel"] != "unknown"]
        kr = Counter(t["key_rel"] for t in conf)
        ob = [t["on_bar"] for _, t in rows if t.get("on_bar") is not None]
        fams[fam] = {
            "mixes": len({m["id"] for m, _ in rows}), "transitions": n,
            "move_share": {k: round(cls.get(k, 0) / n, 3) for k in ("long", "quick", "drop", "loop", "soft")},
            "class_share": {k: round(v / n, 3) for k, v in Counter(t["cls"] for _, t in rows).most_common()},
            "overlap_s": quantiles([t["len"] for _, t in rows]),
            "play_s": quantiles([t["play_a"] for _, t in rows]),
            "key_rel": {k: round(kr.get(k, 0) / max(1, len(conf)), 3) for k in KEYRELS[:-1]},
            "tempo_gap": {**quantiles([t["tempo_gap"] for _, t in rows]),
                          "within_4pct": round(float(np.mean([(t["tempo_gap"] or 1) <= 0.04 for _, t in rows])), 3)},
            "energy_jump_db": quantiles([t["jump"] for _, t in rows]),
            "on_bar": round(float(np.mean(ob)), 3) if ob else None,
        }
    hit = float(np.mean([c[0] for c in cv]))
    chance = float(np.mean([c[1] for c in cv]))
    out = {
        "version": 1, "made": time.strftime("%Y-%m-%d"),
        "source": {"mixes": len(mixes), "tracks": int(sum(len(m["tracks"]) for m in mixes)),
                   "transitions": int(sum(len(m["transitions"]) for m in mixes)),
                   "by_family": dict(Counter(m["family"] for m in mixes))},
        "order_model": {"features": FEATS, "coef": [round(float(c), 4) for c in final.coef_[0]],
                        "intercept": round(float(final.intercept_[0]), 4),
                        "cv_top3": round(hit, 3), "cv_top3_chance": round(chance, 3)},
        "families": fams,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{len(mixes)} mixes; next-track top-3 {100 * hit:.1f}% vs chance {100 * chance:.1f}%")
    for f, c in zip(FEATS, final.coef_[0]):
        print(f"  {f:<14} {c:+.3f}")
    for fam, d in fams.items():
        print(fam, d["transitions"], d["move_share"], "overlap", d["overlap_s"].get("p50"), "play", d["play_s"].get("p50"))


if __name__ == "__main__":
    main()
