"""Collect planner labels for the shortlisting model without rendering or playing audio."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import random


def main():
    from eval_engine import load_songs
    from mydj import djprior, genre
    from mydj.mood import MOODS
    from mydj.orderworkers import _init_worker, _ready, _worker

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tracks, ctx, _ = load_songs([args.folder])
    genres = genre.fill(tracks, ctx)
    # Keep the 24-song timing benchmark entirely outside training.
    skip = {t.fingerprint for t in random.Random(33).sample(tracks, 24)}
    unique = {t.fingerprint: i for i, t in enumerate(tracks) if t.fingerprint not in skip and _ready(ctx[i])}
    ids = list(unique.values())
    random.Random(420).shuffle(ids)
    if len(ids) < 120:
        raise ValueError("Need at least 120 fully learned songs after reserving the benchmark")
    pairs = []
    for k in range(6):
        group = ids[k::6]
        for i in group:
            def cost(j):
                return djprior.harmonic_cost(tracks[i], tracks[j]) + (genres[i] != genres[j])
            near = sorted((j for j in group if j != i), key=cost)
            for j in (near[0], near[1], near[5]):
                pairs.append((i, j, k))
    with args.output.open("x", encoding="utf-8") as f, ProcessPoolExecutor(4, initializer=_init_worker) as pool:
        jobs = ((ctx[i], ctx[j], genres[i], genres[j], MOODS["normal"]) for i, j, _ in pairs)
        for n, ((i, j, fold), score) in enumerate(zip(pairs, pool.map(_worker, jobs)), 1):
            row = [tracks[i].fingerprint, tracks[j].fingerprint, genres[i], genres[j], fold, score]
            print(json.dumps(row), file=f)
            if n % 100 == 0:
                f.flush()
                print(n, "/", len(pairs), flush=True)
    print(len(pairs), "directed pairs")


if __name__ == "__main__":
    main()
