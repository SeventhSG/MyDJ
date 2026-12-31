"""Fit the taste model (src/mydj/tastemodel.py) on the listener's thumbs and report how well it
does on votes it has not seen.

    python tools/fit_taste.py ratings.jsonl [older-ratings.jsonl ...] [--save]

A thumb is one (pair, move, mood), the latest vote counts. Held out twice: ten folds that never
split a pair of songs, and whole listening sessions. A logistic regression with strong shrinkage."""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

C = 0.1


def votes(paths):
    out = []
    for p in paths:
        d = {}
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            r = json.loads(line) if line.strip() else {}
            if "vote" not in r:
                continue
            k = (r["a"], r["b"], r["move"], r.get("mood", ""))
            d.pop(k, None)
            if r["vote"]:
                d[k] = r
        out += d.values()
    return sorted(out, key=lambda r: r["t"])


def main() -> int:
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score

    from mydj import tastemodel as tm
    from mydj.analysis import TrackAnalysis

    ap = argparse.ArgumentParser()
    ap.add_argument("ratings", nargs="+")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    folder, songs, rows = Path(os.environ["LOCALAPPDATA"]) / "MyDJ" / "analysis", {}, []
    for r in votes(a.ratings):
        try:
            for f in (r["a"], r["b"]):
                if f not in songs:
                    songs[f] = TrackAnalysis.from_json((folder / f"{f}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        fam = tm.family(r["move"])
        rows.append((r, [*tm.facts(songs[r["a"]], songs[r["b"]]), *[float(fam == k) for k in tm.FAMILIES]]))
    X = np.array([x for _, x in rows])
    y = np.array([r["vote"] > 0 for r, _ in rows], int)
    t = np.array([r["t"] for r, _ in rows])
    pairs = {}
    pg = np.array([pairs.setdefault(frozenset((r["a"], r["b"])), len(pairs)) for r, _ in rows])
    fold = np.random.default_rng(0).permutation(len(pairs))[pg] % 10
    session = np.cumsum(np.r_[0, np.diff(t) > 3 * 3600])

    def fit(X, y):
        mu, sd = X.mean(0), X.std(0) + 1e-6
        m = LogisticRegression(C=C, max_iter=2000).fit((X - mu) / sd, y)
        w = m.coef_[0] / sd
        return w, float(m.intercept_[0] - (w * mu).sum())

    for name, g in (("pairs", fold), ("sessions", session)):
        p = np.zeros(len(y))
        for k in np.unique(g):
            w, b = fit(X[g != k], y[g != k])
            p[g == k] = X[g == k] @ w + b
        print(f"held out by {name}: AUC {roc_auc_score(y, p):.3f}, right {np.mean((p > 0) == y):.0%} (always up: {y.mean():.0%})")
    w, b = fit(X, y)
    n = len(tm.FACTS)
    share = X[:, n:].mean(0)
    move = w[n:] - float((share * w[n:]).sum())              # centred: an average move gets nothing
    model = {"version": tm.VERSION, "votes": len(y), "pair": dict(zip(tm.FACTS, np.round(np.minimum(w[:n], 0.0), 3).tolist())),
             "move": dict(zip(tm.FAMILIES, np.round(move, 3).tolist()))}
    print(json.dumps(model))
    if a.save:
        tm.FILE.write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
