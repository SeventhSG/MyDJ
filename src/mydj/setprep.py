"""Low-cost selection for the opening songs and successive queue batches."""
import os
import time

from . import djprior, genre
from .mood import MOODS, arc_target, track_energy

# Set programming: a DJ plays a style in a run and changes it rarely, on a song that bridges.
# Leaving a genre while it still has songs waiting costs more than any energy or tempo miss, so
# runs only break for a far better match. A change goes to a neighbouring style (rap to pop)
# before a far one (rock to rap), and a far one only when nothing closer is left.
GENRE_STAY = 30.0
GENRE_STEP = {-1: 4.0, 0: 0.0, 1: 10.0, 2: 28.0}
# Beatmixing holds within about 4% (Rock The Dancefloor); past that the tempo resets audibly.
TEMPO_FREE = 0.04
TEMPO_COST = 400.0
# 2026-12-18 hip hop set: 72 into 143 BPM and keys 5 to 7 apart sounded "unrelated".
HALF_DOUBLE = 15.0   # a half or double time pair
# Songs that sound unlike each other (genrenet.alike under ALIKE_OK) cost more side by side. In
# Ozan's votes the least alike third was liked least (25% against 65%, older votes 45 against 54).
ALIKE = 20.0
ALIKE_OK = 0.3
MATCH = 8.0          # weight of the key and tempo match (djprior.harmonic_cost, 0 to about 6.5)


def unlike_costs(tracks, contexts):
    """Cost of every pair by how different the two songs sound; 0 where that is not known."""
    import numpy as np

    from .genrenet import alike

    embs = [genre.features(t, c.vm, measure=False).get("emb") for t, c in zip(tracks, contexts)] if ALIKE else []
    sim = alike(embs) if embs else np.full((len(tracks), len(tracks)), np.nan)
    return ALIKE * np.maximum(0.0, ALIKE_OK - np.nan_to_num(sim, nan=1.0))


def take(paths, contexts, tags, mood, count, previous=None, position=0, total=None, journey=()):
    from .ratings import listener_profile, order_bias
    from .compat import tempo_gap
    from .ordermodel import predict_row

    songs = list(paths)
    if previous:
        songs.append(previous)
    tracks = [contexts[p].ta for p in songs]
    genres = genre.fill(tracks, [contexts[p] for p in songs], [tags.get(p, "") for p in songs])
    energy = track_energy(tracks)
    unlike = unlike_costs(tracks, [contexts[p] for p in songs])
    arc = journey or ("wave" if mood == "auto" else MOODS[mood].arc)
    weight = 12.0 if journey else 2.5
    profile = listener_profile("normal" if mood == "auto" else mood)
    last = len(paths) if previous else None
    indices = list(range(len(paths)))
    left = {}
    for j in indices:
        left[genres[j].lower()] = left.get(genres[j].lower(), 0) + 1
    result = []
    while indices and len(result) < count:
        fraction = (position + len(result)) / max(1, (total or len(paths)) - 1)
        target = arc_target(fraction, arc)

        def cost(j):
            penalty = weight * (energy[j] - target) ** 2
            if last is None:
                return penalty
            a, b = tracks[last], tracks[j]
            gap, ratio = tempo_gap(a.bpm, b.bpm)
            same = genres[last].lower() == genres[j].lower()
            style = 0.0 if same else (GENRE_STEP[genre.genre_gap(genres[last], genres[j])]
                                      + (GENRE_STAY if left.get(genres[last].lower(), 0) else 0.0))
            # Continue penalizing large resets after harmonic_cost saturates.
            return (penalty + MATCH * djprior.harmonic_cost(a, b)
                    + TEMPO_COST * max(0, gap - TEMPO_FREE) + (HALF_DOUBLE if ratio != 1 else 0)
                    + style + unlike[last, j]
                    - 2 * djprior.order_score(a, b, energy[last], energy[j])
                    - order_bias(a.fingerprint, b.fingerprint, mood, gap, profile=profile))

        nearby = sorted(indices, key=cost)[:8]
        if last is not None and mood in ("normal", "auto", "hype"):
            prob = predict_row(contexts[songs[last]], genres[last],
                               [(contexts[songs[j]], genres[j]) for j in nearby])
            if prob is not None:
                nearby = [j for _, j in sorted((cost(j) - 8 * p, j) for j, p in zip(nearby, prob))]
        last = nearby[0]
        indices.remove(last)
        left[genres[last].lower()] -= 1
        result.append(last)
    if previous is None and count >= len(paths) > 3:
        result = _polish(result, tracks, genres, energy, arc, mood, profile, position, total or len(paths), unlike)
    return [paths[j] for j in result]


def _polish(order, tracks, genres, energy, arc, mood, profile, position, total, unlike, budget_s=1.0):
    """Greedy picks strand awkward songs at the end. Move single songs and runs of up to three
    to where the whole set scores better: genre changes, tempo resets, key clashes, the
    listener's votes and the energy curve, all counted over the full order."""
    import numpy as np

    from .compat import tempo_gap
    from .ratings import order_bias

    n = len(order)
    C = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            a, b = tracks[i], tracks[j]
            gap, ratio = tempo_gap(a.bpm, b.bpm)
            style = 0.0 if genres[i].lower() == genres[j].lower() else GENRE_STAY + GENRE_STEP[genre.genre_gap(genres[i], genres[j])]
            C[i, j] = (MATCH * djprior.harmonic_cost(a, b) + TEMPO_COST * max(0, gap - TEMPO_FREE) + (HALF_DOUBLE if ratio != 1 else 0)
                       + style + unlike[i, j] - 2 * djprior.order_score(a, b, energy[i], energy[j])
                       - order_bias(a.fingerprint, b.fingerprint, mood, gap, profile=profile))
    T = np.array([arc_target((position + k) / max(1, total - 1), arc) for k in range(n)])
    E = np.asarray(energy, float)
    weight = 12.0 if isinstance(arc, tuple) else 2.5

    def score(o):
        o = np.asarray(o)
        return float(C[o[:-1], o[1:]].sum() + weight * ((E[o] - T) ** 2).sum())

    best, best_s = list(order), score(order)
    deadline = time.perf_counter() + budget_s
    improved = True
    while improved and time.perf_counter() < deadline:
        improved = False
        for size in (1, 2, 3):
            for i in range(n - size + 1):
                seg, rest = best[i:i + size], best[:i] + best[i + size:]
                for k in range(len(rest) + 1):
                    if k == i:
                        continue
                    cand = rest[:k] + seg + rest[k:]
                    sc = score(cand)
                    if sc < best_s - 1e-6:
                        best, best_s, improved = cand, sc, True
                        break
                if time.perf_counter() > deadline:
                    return best
    return best


def transcriptions(session, paths):
    """Run one local stem per idle step. No model downloads or network fallback."""
    from . import hardware
    from .words import MODEL, transcribe
    model = None
    unavailable = False

    def load():          # only if no graphics card does the transcription
        nonlocal model, unavailable
        if model is None:
            try:
                from faster_whisper import WhisperModel
                model = WhisperModel(MODEL, device="cpu", compute_type="int8",
                                     local_files_only=True, cpu_threads=hardware.lyric_threads())
            except (ImportError, OSError, ValueError, RuntimeError):
                unavailable = True
                raise
        return model

    told = False
    for path in paths:
        ctx = session.ctx.get(path)
        if ctx is None or ctx.words is not None:
            continue
        tries = 0
        while True:
            unavailable = False
            try:
                words = transcribe(ctx.ta, load)
                with session.compute:
                    ctx.words = words
            except Exception as exc:
                if not unavailable:
                    session.out.event("progress", task="lyrics_failed", error=type(exc).__name__)
            if not unavailable:
                break
            if not told:
                told = True
                session.out.event("progress", task="lyrics_unavailable")
            # A new PC downloads the models in the background (the installer's ".models" marker
            # says they are all there): ask again every two minutes, for an hour at most.
            tries += 1
            if os.path.exists(".models") or tries > 30:
                return
            until = time.monotonic() + 120
            while time.monotonic() < until:
                time.sleep(1)
                yield ""
        yield path
