"""Train V3 from local exploration and live judgments. Store aggregate coefficients only."""
from collections import Counter
from functools import lru_cache
import hashlib
import json
import re

import numpy as np

from mydj import judge, movequality
from mydj.analysis import cache_dir, TrackAnalysis
from mydj.djprior import KIND


@lru_cache(None)
def track(fp):
    if not re.fullmatch("[a-f0-9]{32}", fp):
        raise ValueError("Bad fingerprint")
    return TrackAnalysis.from_json((cache_dir() / (fp + ".json")).read_text(encoding="utf-8"))


def main():
    groups = {}
    night = judge.judge_path().parent / "night"
    for path in (night / "train_v2.jsonl", night / "explore_v14.jsonl", judge.judge_path()):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                a, b, move = row["a"], row["b"], row["move"]
                if move not in KIND:
                    continue
                x = movequality.features(track(a), track(b))
                y = float(row["score"])
                if not 0 <= y <= 100 or not np.isfinite(x).all():
                    continue
            except (OSError, KeyError, TypeError, ValueError):
                continue
            fold = hashlib.sha256("".join(sorted((a, b))).encode()).digest()[0] % 5
            groups.setdefault(move, []).append((fold, x, y, (a, b)))
    weights, errors = {}, []
    for move, rows in groups.items():
        counts = Counter(pair for _, _, _, pair in rows)
        if len(counts) < 20:
            continue
        f, x, y, w = map(np.asarray, zip(*[(k, vec, score, 1 / counts[pair]) for k, vec, score, pair in rows]))

        def fit(mask):
            z = x[mask].T * w[mask]
            reg = np.eye(x.shape[1]) * 6
            reg[0, 0] = 0
            return np.linalg.solve(z @ x[mask] + reg, z @ y[mask])

        for k in range(5):
            test = f == k
            pred = x[test] @ fit(~test)
            ref = np.average(y[~test], weights=w[~test])
            errors.extend(zip(w[test], (pred - y[test]) ** 2, (ref - y[test]) ** 2))
        weights[move] = fit(f >= 0).round(6).tolist()
    w, err, ref = np.asarray(errors).T
    rmse, baseline = np.sqrt(np.average([err, ref], weights=w, axis=1))
    print(len(errors), "ratings,", int(round(sum(w))), "distinct pair/moves,", len(weights), "moves")
    print(f"Pair-held-out RMSE {rmse:.3f}, move average {baseline:.3f}")
    if not rmse < baseline:
        raise SystemExit("No gain, keeping previous model")
    data = {"version": 3, "rows": len(errors), "weights": weights}
    movequality.MODEL.write_bytes((json.dumps(data, sort_keys=True) + "\n").encode())


if __name__ == "__main__":
    main()
