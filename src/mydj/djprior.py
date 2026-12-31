"""What real DJs do, learned from their mixes (tools/mixlearn).

data/dj_priors.json is made by tools/mixlearn/learn.py from DJ mixes: every track's played
tempo, key and energy, and every handover's length and kind. Three things come from it:

  order_score    how likely a real DJ is to play B right after A (a logistic model on tempo
                 relation, key relation and energy step; trained on which track really came next
                 against the other tracks of the same set)
  harmonic_cost  the hard rule on top: keys that clash and tempos far apart cost points in the
                 running order, whatever the genre
  nudge_moves    the mix of transition kinds real DJs of a genre use (long blends, quick cuts,
                 loops, soft exits). A set that leans on one kind is pulled back toward the real
                 mix, so the same move does not keep winning

No file, or any error: every function returns a neutral answer and MyDJ carries on as before.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

KEYRELS = ("same", "relative", "adjacent", "boost", "diagonal", "clash", "unknown")
# MyDJ's moves by the kind of handover a listener hears (same kinds the miner measures).
KIND = {"blend": "long", "mashup": "long", "trade": "long", "bass_swap": "long", "filter_swap": "long",
        "drums_in": "quick", "scratch_in": "quick", "drum_bridge": "quick",
        "cut": "drop", "echo_cut": "drop", "roll_drop": "drop", "acapella_drop": "drop", "echo_out": "drop",
        "spinback": "drop", "brake": "drop",
        "lyric_loop": "loop", "loop_roll": "loop", "vocal_over_loop": "loop", "bend": "loop",
        "ease": "soft", "filter_out": "soft", "fade": "soft", "filter_echo": "soft",
        # djmoves (2026-12-13)
        "drop_swap": "drop", "vocal_throw": "drop", "reverse_in": "drop", "stutter_in": "loop", "gate_chop": "drop",
        "scratch_out": "drop", "freeze_wash": "soft", "ride": "long", "double_drop": "long", "juggle": "quick"}
KINDS = ("long", "quick", "drop", "loop", "soft")
NUDGE = 3.0              # planner points per unit of share gap (target share minus the set's share)
NUDGE_CAP = 1.5          # most the nudge moves one candidate
# The listener's taste over the average DJ (Ozan, 2026-12-12): real club DJs exit softly in about a
# third of handovers, but "too much ease" was his complaint, and he loves loops and bends that the
# mixes rarely show. So soft exits aim at most at SOFT_MAX, every kind keeps at least KIND_MIN, and
# the nudge only lifts kinds the set is short of (overuse is the variety rule's job in livemix).
SOFT_MAX = 0.20
KIND_MIN = 0.08
WINDOW = 10              # handovers the set's own mix is counted over
# Running order: key relation and tempo gap cost (on top of the learned score).
KEY_COST = {"same": 0.0, "relative": 0.2, "adjacent": 0.2, "boost": 0.8, "diagonal": 1.0, "unknown": 0.8,
            "clash": 2.5}


@lru_cache(maxsize=1)
def load() -> dict | None:
    try:
        d = json.loads((Path(__file__).parent / "data" / "dj_priors.json").read_text(encoding="utf-8"))
        return d if d.get("version") == 1 else None
    except Exception:  # noqa: BLE001 - no priors: neutral answers
        return None


def family(genre: str) -> str | None:
    if not genre:
        return None
    from .genre import FAMILY, _canon
    return FAMILY.get(_canon(genre))


def _features(ta, tb, za: float, zb: float) -> list[float]:
    from .compat import key_relation, tempo_gap

    gap, k = tempo_gap(ta.bpm, tb.bpm) if ta.bpm and tb.bpm else (0.1, 1.0)
    rel, _ = key_relation(ta, tb)
    de = zb - za
    return [min(gap, 0.3), float(gap <= 0.04), float(k != 1.0), *[float(rel == r) for r in KEYRELS],
            max(de, 0.0), max(-de, 0.0), abs(de)]


def order_score(ta, tb, za: float = 0.0, zb: float = 0.0) -> float:
    """Log-odds that a DJ plays tb right after ta (0 when there is no model)."""
    d = load()
    if not d:
        return 0.0
    m = d["order_model"]
    return float(sum(c * x for c, x in zip(m["coef"], _features(ta, tb, za, zb))) + m["intercept"])


def harmonic_cost(ta, tb) -> float:
    """Running-order cost of the pair's key and tempo: 0 for a perfect pair, up to about 5."""
    from .compat import key_relation, tempo_gap

    gap, _ = tempo_gap(ta.bpm, tb.bpm) if ta.bpm and tb.bpm else (0.1, 1.0)
    rel, _ = key_relation(ta, tb)
    tempo = 0.0 if gap <= 0.04 else min(4.0, (gap - 0.04) * 50)      # 8% -> 2.0, 12% and over -> 4.0
    return KEY_COST[rel] + tempo


def target_mix(genre_a: str, genre_b: str) -> dict[str, float] | None:
    """The share of each kind of handover real DJs use for this pair's genres."""
    d = load()
    if not d:
        return None
    fams = d["families"]
    picks = [fams[f]["move_share"] for f in (family(genre_a), family(genre_b)) if f in fams]
    if not picks:
        tot = sum(v["transitions"] for v in fams.values()) or 1
        raw = {k: sum(v["move_share"][k] * v["transitions"] for v in fams.values()) / tot for k in KINDS}
    else:
        raw = {k: sum(p[k] for p in picks) / len(picks) for k in KINDS}
    raw["soft"] = min(raw["soft"], SOFT_MAX)
    raw = {k: max(v, KIND_MIN) for k, v in raw.items()}
    tot = sum(raw.values())
    return {k: v / tot for k, v in raw.items()}


def nudge_moves(cands, used: list[str], genre_a: str = "", genre_b: str = "") -> None:
    """Lift the kinds of handover this set is short of, against what real DJs of the genre use."""
    tgt = target_mix(genre_a, genre_b)
    if not tgt or not cands:
        return
    recent = [KIND[u] for u in used[-WINDOW:] if u in KIND]
    n = len(recent)
    for p in cands:
        k = KIND.get(p.technique)
        if k is None:
            continue
        # The set's share, starting from the real mix (two handovers' worth) so a short set is
        # not pushed around by one move.
        have = (recent.count(k) + 2.0 * tgt[k]) / (n + 2.0)
        d = min(NUDGE_CAP, NUDGE * (tgt[k] - have))
        if k == "soft":
            d = max(-NUDGE_CAP, d)   # the one kind Ozan said was overused: pushed down past its share
        elif d < 0:
            continue
        if abs(d) >= 0.05:
            p.score += d
            p.reasons.append(f"real DJs: {k} handovers are {100 * tgt[k]:.0f}% of their mixes, "
                             f"this set {100 * have:.0f}% ({d:+.1f})")


def overlap_s(genre_a: str, genre_b: str) -> float | None:
    """Median overlap of real handovers for the pair's genres (seconds), or None."""
    d = load()
    if not d:
        return None
    vals = [d["families"][f]["overlap_s"].get("p50") for f in (family(genre_a), family(genre_b))
            if f in d["families"]]
    vals = [v for v in vals if v]
    return sum(vals) / len(vals) if vals else None


def pick(cands, seed: str, tie: float = 0.6, temp: float = 0.3, prev: str | None = None):
    """The best candidate, but among those within `tie` points of it, a weighted draw.

    Real DJs do not play the single top-scoring move every time two songs look alike: near
    ties are where the same move kept winning. The draw is seeded by the pair and its place in
    the set, so a replan of the same set picks the same move."""
    import random

    best = max(cands, key=lambda p: p.score)
    near = [p for p in cands if p.score >= best.score - tie]
    if prev and any(p.technique != prev for p in near):
        near = [p for p in near if p.technique != prev]      # never the same move twice in a row by chance
        best = max(near, key=lambda p: p.score)
    if len(near) == 1:
        return best
    rng = random.Random(seed)
    w = [math.exp((p.score - best.score) / temp) for p in near]
    return rng.choices(near, weights=w, k=1)[0]
