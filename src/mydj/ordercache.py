"""Bounded local cache for directed, history-free ordering scores only."""
from __future__ import annotations

import hashlib
import json
import math
import tempfile
from pathlib import Path


def _stamp(path):
    try:
        info = path.stat()
        return info.st_size, info.st_mtime_ns
    except FileNotFoundError:
        return None


def _key(*parts):
    return hashlib.sha256(repr(parts).encode("utf-8")).hexdigest()[:32]


class OrderCache:
    def __init__(self, ctx, genres, mood):
        from .judge import judge_path
        from .movemodel import model_path
        from .ratings import ratings_path
        from .stems import stems_dir

        self.path = None
        self.scores = {}
        self.hits = 0
        self.dirty = False
        if not all(hasattr(c, "ta") for c in ctx):
            return
        try:
            root = ratings_path().parent
            stems = stems_dir()
            # Bump the schema when the move planner or its score weights change.
            self.version = _key(4, mood, *map(_stamp, (ratings_path(), model_path(), judge_path(),
                                                      Path(__file__).parent / "data" / "dj_priors.json")))
            suffixes = ("drums.flac", "vocals.flac", "instbars.npy", "drumlvl.json", "sub.json", "drumbars.npy")
            self.ids = [_key(c, g, *(_stamp(stems / f"{c.ta.fingerprint}_{suffix}") for suffix in suffixes))
                        for c, g in zip(ctx, genres)]
            self.path = root / f"order-{mood.name}.json"
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("version") == self.version and isinstance(data.get("scores"), dict):
                self.scores = data["scores"]
        except (OSError, ValueError):
            pass

    def lookup(self, i, j):
        if self.path is None:
            return None
        key = self.ids[i] + self.ids[j]
        value = self.scores.pop(key, None)
        if type(value) in (int, float) and -10000 <= value <= 12 and math.isfinite(value):
            self.hits += 1
            self.scores[key] = value
            return value
        return None

    def put(self, i, j, value):
        if self.path is not None:
            self.scores[self.ids[i] + self.ids[j]] = float(value)
            self.dirty = True

    def save(self):
        if not self.dirty:
            return
        try:
            scores = dict(list(self.scores.items())[-50000:])
            with tempfile.TemporaryDirectory(dir=self.path.parent) as folder:
                pending = Path(folder) / self.path.name
                with pending.open("w", encoding="utf-8") as f:
                    json.dump({"version": self.version, "scores": scores}, f, allow_nan=False)
                pending.replace(self.path)
                self.dirty = False
        except (OSError, ValueError):
            pass


def warm_pairs(ctx, genres):
    """Yield after each idle estimate. The caller holds the session compute lock per step."""
    import heapq
    from . import djprior, genre, livemix
    from .mood import MOODS
    from .orderworkers import _ready

    tracks = [c.ta for c in ctx]
    genres = genre.fill(tracks, ctx, genres)
    mood = MOODS["normal"]
    ready = [i for i, c in enumerate(ctx) if _ready(c)]
    if len(ready) < 2:
        return
    cache = OrderCache(ctx, genres, mood)
    if cache.path is None:
        return
    stamp = _stamp(cache.path)
    pending = 0
    for i in ready:
        def distance(j):
            change = 0 if genres[i] == genres[j] else 1
            return djprior.harmonic_cost(tracks[i], tracks[j]) + change

        for j in heapq.nsmallest(2, (k for k in ready if k != i), key=distance):
            if _stamp(cache.path) != stamp:
                # Foreground work saved a newer snapshot while we were paused.
                return
            if cache.lookup(i, j) is None:
                previous = livemix.GENRE_OF.copy()
                try:
                    livemix.GENRE_OF.update({tracks[k].path: genres[k] for k in (i, j)})
                    score = livemix.order_score(ctx[i], ctx[j], genres[i], genres[j], mood)
                finally:
                    livemix.GENRE_OF.clear()
                    livemix.GENRE_OF.update(previous)
                cache.put(i, j, score)
                pending += 1
                if pending >= 8:
                    cache.save()
                    stamp = _stamp(cache.path)
                    pending = 0
                yield True
        yield False
    if _stamp(cache.path) == stamp:
        cache.save()
