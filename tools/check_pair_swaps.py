"""Silent experiment on cached songs. Never changes the live queue or trains a model."""
import random
from functools import lru_cache
from itertools import permutations
from pathlib import Path

from mydj import genre, ratings, setprep
from mydj.analysis import TrackAnalysis, cache_dir
from mydj.compat import key_relation, tempo_gap
from mydj.mood import MOODS, arc_target, track_energy
from mydj.planner_vocal import load_context


def compare(order, ctx, mood, *, relaxed=False):
    songs = [ctx[p].ta for p in order]
    styles = genre.fill(songs, [ctx[p] for p in order])
    energy = track_energy(songs)
    n = len(order)
    target = [arc_target(k / (n - 1), MOODS[mood].arc) for k in range(n)]
    profile = ratings.listener_profile(mood)

    @lru_cache(None)
    def edge(i, j):
        a, b = songs[i], songs[j]
        rel, distance = key_relation(a, b)
        gap, ratio = tempo_gap(a.bpm, b.bpm)
        bias = ratings.order_bias(a.fingerprint, b.fingerprint, mood, gap, profile=profile)
        return (int(distance >= 3 and rel != "unknown"), int(rel == "unknown"),
                int(ratio != 1), int(gap > .06), max(0, gap - setprep.TEMPO_FREE), -bias, distance)

    def totals(seq, indices):
        return tuple(map(sum, zip(*(edge(seq[k], seq[k + 1]) for k in indices))))

    seq = list(range(n))
    before = totals(seq, range(n - 1))
    # Keep both ends and every genre slot. Include both boundary pairs in each window.
    for i in range(1, n - 2):
        j = i + 1
        while j < min(i + 6, n - 1) and styles[i] and styles[j] == styles[i]:
            j += 1
        edges = range(i - 1, j)
        old = totals(seq, edges)
        if not old[0]:
            continue

        def arc_error(window):
            return sum((energy[k] - target[pos])**2 for pos, k in enumerate(window, i))

        best, limit, score = seq[i:j], arc_error(seq[i:j]), old
        # Report the tradeoff separately if small energy changes and wider tempo gaps
        # are allowed. Keep the same caps on uncertain keys and large tempo jumps.
        if relaxed:
            limit += 0.1
        for window in permutations(best):
            if arc_error(window) > limit:
                continue
            seq[i:j] = window
            new = totals(seq, edges)
            checks = 4 if relaxed else len(old)
            if new[0] < old[0] and new < score and all(new[k] <= old[k] + 1e-9 for k in range(checks)):
                best, score = window, new
        seq[i:j] = best
    assert sorted(seq) == list(range(n))
    assert [styles[k] for k in seq] == styles
    print(mood, "relaxed" if relaxed else "strict",
          "clashes, uncertain, half/double, gaps over 6%, excess gap, negative bias, key steps")
    for label, scores in (("current", before), ("trial", totals(seq, range(n - 1)))):
        print(label, [round(x, 3) for x in scores])
    return [order[k] for k in seq]


def main():
    library = {}
    for path in sorted(cache_dir().glob("*.json")):
        try:
            song = TrackAnalysis.from_json(path.read_text(encoding="utf-8"))
        except (ValueError, TypeError, OSError):
            continue
        if Path(song.path).is_file():
            library[song.path] = song
    paths = random.Random(33).sample(list(library), 82)
    ctx = {p: load_context(library[p]) for p in paths}
    for mood in ("normal", "hype"):
        order = setprep.take(paths, ctx, {}, mood, len(paths))
        compare(order, ctx, mood)
        compare(order, ctx, mood, relaxed=True)


if __name__ == "__main__":
    main()
