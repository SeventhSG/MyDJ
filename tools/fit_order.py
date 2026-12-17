"""Fit the shortlisting model from sample_order.py output. Only numeric weights ship."""
import argparse
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from mydj import ordermodel
from mydj.analysis import TrackAnalysis, cache_dir
from mydj.compat import match


@lru_cache(maxsize=None)
def track(fp):
    if len(fp) != 32 or any(c not in "0123456789abcdef" for c in fp):
        raise ValueError("Invalid fingerprint")
    return TrackAnalysis.from_json((cache_dir() / f"{fp}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def summary(fp, genre, outgoing):
    from mydj.stems import stems_dir
    from mydj.vocals import VocalMap

    ta = track(fp)
    vm = VocalMap.from_dict(json.loads((stems_dir() / f"{fp}_vocalmap.json").read_text(encoding="utf-8")))
    return ordermodel.summary(ta, vm, genre, outgoing)


def fit(x, y):
    mean = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 0.001)
    z = (x - mean) / scale

    def objective(params):
        w = params[1:]
        logits = z @ w + params[0]
        error = expit(logits) - y
        loss = np.sum(np.logaddexp(0, logits) - y * logits) + 60 * (w @ w)
        return loss, np.r_[error.sum(), z.T @ error + 120 * w]

    result = minimize(objective, np.zeros(x.shape[1] + 1), jac=True, method="L-BFGS-B")
    if not result.success:
        raise RuntimeError(result.message)
    weights = result.x[1:] / scale
    return weights, result.x[0] - mean @ weights


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rows", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    x, y, groups = [], [], []
    seen = {}
    for line in args.rows.read_text(encoding="utf-8").splitlines():
        a, b, ga, gb, fold, score = json.loads(line)
        for fp in (a, b):
            if seen.setdefault(fp, fold) != fold:
                raise ValueError("Song shared between folds")
        ta, tb = track(a), track(b)
        x.append(ordermodel.features(match(ta, tb, ga, gb), summary(a, ga, True), summary(b, gb, False)))
        y.append(score >= ordermodel.STRONG)
        groups.append(fold)
    x, y, groups = np.asarray(x, float), np.asarray(y, float), np.asarray(groups)
    if len(y) < 300 or set(groups) != set(range(6)):
        raise ValueError("Need at least 300 rows across six separate song groups")
    preds, baseline = np.zeros_like(y), np.zeros_like(y)
    for k in range(6):
        test = groups == k
        w, bias = fit(x[~test], y[~test])
        preds[test] = expit(x[test] @ w + bias)
        baseline[test] = y[~test].mean()
    err = np.mean((preds - y) ** 2)
    ref = np.mean((baseline - y) ** 2)
    print(f"{len(y)} pairs, {len(seen)} songs, strong {y.mean():.1%}")
    print(f"Out-of-fold Brier score {err:.4f}, constant {ref:.4f} (lower is better)")
    for mask in (preds < 0.4, preds >= 0.7):
        if mask.any():
            print(f"{mask.sum()} pairs, predicted {preds[mask].mean():.1%}, actual {y[mask].mean():.1%}")
    if args.save:
        if not err < ref:
            raise ValueError("No validation gain, leaving the deployed model unchanged")
        w, bias = fit(x, y)
        data = {"version": ordermodel.VERSION, "rows": len(y), "bias": bias, "weights": w.tolist()}
        ordermodel.MODEL.write_bytes((json.dumps(data, indent=2, allow_nan=False) + "\n").encode())


if __name__ == "__main__":
    main()
