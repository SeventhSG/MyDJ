"""Fit the move model from exploration rows (tools/explore.py) and save it for the planner.

Gradient-boosted trees (scikit-learn HistGradientBoostingRegressor) predict the judge's score
from the pair's numbers and the move. Checked by cross-validation grouped by song pair (a pair
never appears in both the training and the test fold), against two baselines: the overall
mean, and the mean of each move. On pairs where several moves were judged, it also reports
what the judge gave the planner's own pick against the model's pick.

Usage: python tools/fit_model.py [rows.jsonl ...] [--save] [--report out.json]
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")


def load(paths):
    from mydj import movemodel

    rows = []
    for p in paths:
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("v") == movemodel.VERSION and len(r["x"]) == len(movemodel.NAMES):
                rows.append(r)
    return rows


VARIANTS = {
    "trees": dict(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=12, l2_regularization=1.0),
    "small": dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=7, min_samples_leaf=20, l2_regularization=3.0),
    "slow": dict(max_iter=600, learning_rate=0.02, max_leaf_nodes=11, min_samples_leaf=15, l2_regularization=2.0),
}


def make(seed=0, variant="trees", **kw):
    from sklearn.ensemble import HistGradientBoostingRegressor

    from mydj import movemodel

    cats = [0, 1] + [movemodel.NAMES.index(c) for c in ("key_rel", "a_exit_section", "b_land_section")
                     if c in movemodel.NAMES]
    params = dict(VARIANTS[variant], categorical_features=cats, random_state=seed, loss="absolute_error")
    params.update(kw)
    return HistGradientBoostingRegressor(**params)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rows", nargs="*")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--report", default="")
    args = ap.parse_args(argv)
    from sklearn.model_selection import GroupKFold

    from mydj import movemodel

    paths = args.rows or [Path(os.environ.get("LOCALAPPDATA", ".")) / "MyDJ" / "explore.jsonl"]
    rows = load(paths)
    if len(rows) < 40:
        print(f"only {len(rows)} rows")
        return 1
    X = np.asarray([r["x"] for r in rows], float)
    y = np.asarray([r["score"] for r in rows], float)
    groups = np.asarray([f"{r['seed']}:{r['pair']}" for r in rows])
    moves = np.asarray([r["move"] for r in rows])
    n_groups = len(set(groups))
    k = min(5, n_groups)
    folds = list(GroupKFold(n_splits=k).split(X, y, groups))
    best_v, best_mae = "trees", 1e9
    for vname in VARIANTS:
        pv = np.zeros_like(y)
        for tr, te in folds:
            pv[te] = make(variant=vname).fit(X[tr], y[tr]).predict(X[te])
        e = float(np.mean(np.abs(pv - y)))
        print(f"variant {vname}: cv mae {e:.2f}")
        if e < best_mae:
            best_v, best_mae = vname, e
    pred = np.zeros_like(y)
    pmove = np.zeros_like(y)
    for tr, te in folds:
        m = make(variant=best_v).fit(X[tr], y[tr])
        pred[te] = m.predict(X[te])
        means = defaultdict(list)
        for mv, s in zip(moves[tr], y[tr]):
            means[mv].append(s)
        mu = float(np.mean(y[tr]))
        pmove[te] = [float(np.mean(means[mv])) if mv in means else mu for mv in moves[te]]
    mae = float(np.mean(np.abs(pred - y)))
    base = float(np.mean(np.abs(np.mean(y) - y)))
    move_mae = float(np.mean(np.abs(pmove - y)))
    # Choice quality on held-out pairs with at least two judged moves.
    by = defaultdict(list)
    for r, pr, pm in zip(rows, pred, pmove):
        by[f"{r['seed']}:{r['pair']}"].append((r, pr, pm))
    nat, mod, mvb, best = [], [], [], []
    for g, items in by.items():
        if len(items) < 2 or not any(r["natural"] for r, _, _ in items):
            continue
        nat.append(next(r["score"] for r, _, _ in items if r["natural"]))
        mod.append(max(items, key=lambda t: t[1])[0]["score"])
        mvb.append(max(items, key=lambda t: t[2])[0]["score"])
        best.append(max(r["score"] for r, _, _ in items))
    rep = {"variant": best_v, "rows": len(rows), "pairs": n_groups, "cv_mae": round(mae, 2), "base_mae": round(base, 2),
           "move_mean_mae": round(move_mae, 2), "choice_pairs": len(nat),
           "planner_pick": round(float(np.mean(nat)), 1) if nat else None,
           "model_pick": round(float(np.mean(mod)), 1) if mod else None,
           "move_mean_pick": round(float(np.mean(mvb)), 1) if mvb else None,
           "oracle": round(float(np.mean(best)), 1) if best else None}
    print(json.dumps(rep, indent=1))
    final = make(variant=best_v).fit(X, y)
    try:
        from sklearn.inspection import permutation_importance

        imp = permutation_importance(final, X, y, n_repeats=3, random_state=0).importances_mean
        top = sorted(zip(movemodel.NAMES, imp), key=lambda t: -t[1])[:10]
        rep["top_features"] = [(n, round(float(v), 2)) for n, v in top]
        print("top features:", ", ".join(f"{n} {v:.2f}" for n, v in rep["top_features"]))
    except Exception:  # noqa: BLE001
        pass
    if args.report:
        Path(args.report).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    if args.save:
        f = movemodel.model_path()
        with open(f, "wb") as fh:
            pickle.dump({"version": movemodel.VERSION, "names": movemodel.NAMES, "model": final,
                         "rows": len(rows), "cv_mae": rep["cv_mae"], "base_mae": rep["base_mae"],
                         "trained": time.strftime("%Y-%m-%d %H:%M")}, fh)
        print("saved", f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
