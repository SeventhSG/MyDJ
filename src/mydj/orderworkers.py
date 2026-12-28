"""Batch independent ordering estimates. Only the parent writes the score cache."""
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack

import numpy as np

from . import hardware


def _init_worker():
    # Below normal priority: replanning a playing set must not take the CPU from its audio.
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)    # BELOW_NORMAL_PRIORITY_CLASS
    else:
        os.nice(5)
    from . import movemodel

    movemodel._load()
    try:
        from threadpoolctl import threadpool_limits
        threadpool_limits(limits=1)
    except ImportError:
        pass


def _worker(args):
    from .livemix import GENRE_OF, order_score

    a, b, ga, gb, mood = args
    GENRE_OF.clear()
    GENRE_OF.update({a.ta.path: ga, b.ta.path: gb})
    return order_score(a, b, ga, gb, mood)


def _ready(c):
    # Derived files are created lazily. Keep first-time stem work in one process.
    from .stems import stems_dir

    root = stems_dir()
    fp = c.ta.fingerprint
    return all((root / f"{fp}_{name}").exists() for name in
               ("instbars.npy", "span.json", "sub.json", "drumlvl.json", "drumbars.npy"))


def score_pairs(ctx, genres, mood, cache, q, seed, base, evaluate, parallel, log):
    """Keep the same stopping rule for serial and parallel batches."""
    n = len(ctx)
    workers = hardware.order_workers() if parallel else 0
    pool = None
    ready = None
    with ExitStack() as stack:
        def batch(pairs):
            nonlocal pool, workers, ready
            missing = []
            for i, j in pairs:
                if np.isnan(q[i, j]):
                    value = cache.lookup(i, j)
                    if value is None:
                        missing.append((i, j))
                    else:
                        q[i, j] = value
            if not missing:
                return
            if workers >= 2 and (pool or len(missing) >= 16):
                if ready is None:
                    ready = list(map(_ready, ctx))
                jobs = [(i, j) for i, j in missing if ready[i] and ready[j]]
                try:
                    if pool is None and len(jobs) >= 16:
                        pool = stack.enter_context(ProcessPoolExecutor(
                            workers, mp_context=multiprocessing.get_context("spawn"), initializer=_init_worker))
                    if pool and jobs:
                        args = ((ctx[i], ctx[j], genres[i], genres[j], mood) for i, j in jobs)
                        for (i, j), value in zip(jobs, pool.map(_worker, args)):
                            q[i, j] = value
                            cache.put(i, j, value)
                except Exception as exc:
                    # A failed spawn or an unpicklable hot-reloaded class must not stop a set.
                    log(f"Parallel scoring unavailable ({type(exc).__name__}), continuing locally")
                    workers = 0
            for i, j in missing:
                if np.isnan(q[i, j]):
                    q[i, j] = evaluate(i, j)
                    cache.put(i, j, q[i, j])

        if seed is None:
            batch((i, j) for i in range(n) for j in range(n) if i != j)
        else:
            from .ordermodel import STRONG, shortlist
            ranked, probability = shortlist(ctx, genres, base, mood.name)
            columns = ranked.T
            first = dict.fromkeys(zip(seed, seed[1:]))
            first.update(dict.fromkeys(enumerate(columns[0])))
            if probability is not None:
                # Combine the first two alternatives to keep workers busy.
                first.update(dict.fromkeys(enumerate(columns[1])))
            batch(first)
            if probability is None:
                for column in columns[1:]:
                    batch((i, j) for i, j in enumerate(column) if np.count_nonzero(q[i] >= STRONG) < 2)
            else:
                # Expand weak exits in one batch, avoiding a long tail of single jobs.
                extra = []
                for i, row in enumerate(ranked):
                    if not np.any(q[i] >= STRONG):
                        options = [j for j in range(2, len(row)) if np.isnan(q[i, row[j]])]
                        options.sort(key=lambda j: -probability[i, j])
                        extra.extend((i, row[j]) for j in options[:2] if probability[i, j] >= 0.4)
                batch(extra)
