"""Thumbs up and thumbs down on transitions, and what the planner learns from them.

Votes are stored one per line in %LOCALAPPDATA%/MyDJ/ratings.jsonl:
    {"t": unix time, "a": fingerprint, "b": fingerprint, "move": technique, "mood": name, "vote": 2 | 1 | -1 | 0}
A later vote on the same pair, move and mood replaces the earlier one; 0 takes a vote back.
2 is a super like (dev builds): it counts double.

Super likes and comments also go to %LOCALAPPDATA%/MyDJ/feedback.jsonl with the transition's
details (titles, move, plan, judge verdict), the training set for a later fine tune:
    {"t", "a", "b", "move", "mood", "vote" or "note", "ctx": {...}}

The planner learns three things from them:
- approval by tempo gap, and which moves beat that group's average;
- a move's standing: every vote on that move counts (full weight in the same mood, half in another,
  and recent votes more: a vote's weight halves every HALF_LIFE_D days, since the engine changes
  between listens), shrunk towards zero so one vote nudges and many votes push (at most +-2.5);
- a pair's memory: a thumbs down on this exact pair and move keeps it from being repeated,
  a thumbs up makes it likely again.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

MOVE_CAP = 2.5          # most a move's standing can add or take away
PAIR_DOWN = -8.0        # this pair with this move was voted down: almost never again
PAIR_UP = 3.0
PAIR_SUPER = 5.0        # this pair with this move was super liked: do it again
SUPER = 2
TRAIN_AT = 100          # noted transitions before a fine tune is worth it
HALF_LIFE_D = 4.0       # days for an old vote to count half
WIDE_GAP = 0.16

_lock = threading.Lock()
_memo: tuple[float, dict] | None = None


def ratings_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "ratings.jsonl"


def feedback_path() -> Path:
    return ratings_path().with_name("feedback.jsonl")


def _append(f: Path, row: dict) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(row, default=str, ensure_ascii=False)
    with _lock, f.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _noted_keys() -> set:
    """(a, b, move) of every transition with a comment."""
    keys = set()
    try:
        with feedback_path().open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                    if r.get("note"):
                        keys.add((str(r["a"]), str(r["b"]), str(r["move"])))
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return keys


def noted() -> dict:
    """How many transitions carry a vote or a comment, and how many until a fine tune."""
    keys = {(a, b, mv) for (a, b, mv, _md) in _load()} | _noted_keys()
    supers = sum(1 for (v, _t) in _load().values() if v == SUPER)
    return {"noted": len(keys), "super": supers, "train_at": TRAIN_AT}


def note(a: str, b: str, move: str, mood: str, text: str, ctx: dict | None = None) -> dict:
    """Store a comment on one transition."""
    text = (text or "").strip()[:1000]
    if not text:
        raise ValueError("The comment is empty")
    _append(feedback_path(), {"t": round(time.time()), "a": a, "b": b, "move": move, "mood": mood,
                              "note": text, "ctx": ctx or {}})
    return noted()


def record_skip(a, b, move, mood):
    _append(ratings_path(), {"t": round(time.time()), "a": a, "b": b, "move": move,
                             "mood": mood, "skip": True})


@lru_cache(maxsize=4)
def _skips(path, version):
    counts = {}
    try:
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                    if row.get("skip") is True:
                        key = (row["a"], row["b"], row["move"], row["mood"])
                        counts[key] = counts.get(key, 0) + 1
                except (KeyError, ValueError, TypeError, AttributeError):
                    continue
    except OSError:
        pass
    return counts


def _load() -> dict:
    """{(a, b, move, mood): (vote, unix time)}, the latest vote per key."""
    global _memo
    f = ratings_path()
    try:
        m = f.stat().st_mtime
    except OSError:
        return {}
    if _memo is not None and _memo[0] == m:
        return _memo[1]
    votes: dict = {}
    try:
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                    key = (str(r["a"]), str(r["b"]), str(r["move"]), str(r.get("mood") or ""))
                    v = int(r["vote"])
                    t = float(r.get("t") or 0)
                except (ValueError, KeyError, TypeError):
                    continue                      # a damaged line is skipped, not fatal
                if v == 0:
                    votes.pop(key, None)
                elif v in (SUPER, 1, -1):
                    votes[key] = (v, t)
    except OSError:
        return {}
    _memo = (m, votes)
    return votes


def record(a: str, b: str, move: str, mood: str, vote: int, ctx: dict | None = None) -> dict:
    """Store a vote (2 super like, 1, -1, or 0 to take it back). Returns the move's new standing."""
    if vote not in (SUPER, 1, 0, -1):
        raise ValueError("vote must be 2, 1, 0 or -1")
    _append(ratings_path(), {"t": round(time.time()), "a": a, "b": b, "move": move, "mood": mood, "vote": vote})
    if vote == SUPER:
        _append(feedback_path(), {"t": round(time.time()), "a": a, "b": b, "move": move, "mood": mood,
                                  "vote": vote, "ctx": ctx or {}})
    return {"move": move, "standing": round(move_bias(move, mood), 2), "votes": count(move), **noted()}


def count(move: str) -> dict:
    up = down = sup = 0
    for (_, _, mv, _), (v, _t) in _load().items():
        if mv == move:
            up += v > 0
            down += v < 0
            sup += v == SUPER
    return {"up": up, "down": down, "super": sup}


def move_bias(move: str, mood: str) -> float:
    s = n = 0.0
    now = time.time()
    for (_, _, mv, md), (v, t) in _load().items():
        if mv == move:
            age_d = max(0.0, now - t) / 86400.0 if t else 30.0
            w = (1.0 if md == mood else 0.5) * 0.5 ** (age_d / HALF_LIFE_D)
            s += w * v
            n += w
    if n == 0:
        return 0.0
    return max(-MOVE_CAP, min(MOVE_CAP, 2.0 * s / (n + 3.0)))


@lru_cache(maxsize=2048)
def _bpm(folder: Path, fp: str) -> float | None:
    if not re.fullmatch("[0-9a-f]{32}", fp):
        return None
    try:
        bpm = float(json.loads((folder / f"{fp}.json").read_text(encoding="utf-8"))["bpm"])
        return bpm if 0 < bpm < 500 else None
    except (OSError, KeyError, ValueError, TypeError):
        return None


def _fit(votes, mood, folder):
    """Estimate approval by tempo range, then shrink sparse move histories toward it."""
    from .compat import tempo_gap

    totals = {}
    pairs = {}
    for (a, b, move, md), (vote, _) in votes.items():
        ba, bb = _bpm(folder, a), _bpm(folder, b)
        if not ba or not bb:
            continue
        wide = tempo_gap(ba, bb)[0] >= WIDE_GAP
        weight = (1 if md == mood else 0.5) * abs(vote)
        for key in (None, wide, (wide, move)):
            yes, n = totals.get(key, (0, 0))
            totals[key] = yes + weight * (vote > 0), n + weight
        pairs.setdefault((a, b), []).append(vote)
    return totals, pairs


@lru_cache(maxsize=12)
def _profile(path, version, mood):
    return _fit(_load(), mood, path.parent / "analysis")


def listener_profile(mood):
    votes = _load()
    return _profile(ratings_path(), _memo[0], mood) if votes and _memo else ({}, {})


def _rates(totals, gap, move=None):
    wide = gap >= WIDE_GAP

    def rate(key, prior, strength):
        yes, n = totals.get(key, (0, 0))
        return (yes + strength * prior) / (n + strength)

    base = rate(None, 0.5, 4)
    group = rate(wide, base, 10)
    return base, group, rate((wide, move), group, 6)


def order_bias(a, b, mood, gap, *, profile=None):
    totals, pairs = listener_profile(mood) if profile is None else profile
    base, group, _ = _rates(totals, gap)
    # A rejected move is weak evidence against the pairing. Leave other moves viable.
    return 12 * (group - base) + max(-3, min(3, sum(pairs.get((a, b), ()))))


def pair_vote(a: str, b: str, move: str) -> int:
    """The latest vote on this exact pair and move in any mood (0 if none)."""
    votes = [(t, x) for (pa, pb, mv, _), (x, t) in _load().items() if pa == a and pb == b and mv == move]
    return max(votes, default=(0, 0))[1]


def adjust(cands, a_fp: str, b_fp: str, mood: str, gap: float = 0.0) -> None:
    """Add the listener's votes to each candidate move's score, with a reason when they matter."""
    votes = _load()
    skips = _skips(ratings_path(), _memo[0]) if _memo else {}
    if not votes and not skips:
        return
    totals, _ = listener_profile(mood)
    biases = {}
    for move in {p.technique for p in cands}:
        _, group, approval = _rates(totals, gap, move)
        mb = move_bias(move, mood) + 6 * (approval - group)
        biases[move] = max(-MOVE_CAP, min(MOVE_CAP, mb)), pair_vote(a_fp, b_fp, move)
    for p in cands:
        mb, pv = biases[p.technique]
        skipped = skips.get((a_fp, b_fp, p.technique, mood), 0)
        if not pv and skipped >= 2:
            p.score -= min(1.5, skipped * 0.3)
            p.reasons.append("You skipped this handover more than once")
        p.score += mb + (PAIR_DOWN if pv < 0 else PAIR_SUPER if pv == SUPER else PAIR_UP if pv > 0 else 0.0)
        if pv == SUPER:
            p.reasons.append("you super liked this exact mix before")
        elif pv < 0:
            p.reasons.append("you gave this exact mix a thumbs down before")
        elif pv > 0:
            p.reasons.append("you gave this exact mix a thumbs up before")
        elif abs(mb) >= 0.5:
            p.reasons.append("you have liked this move" if mb > 0 else "you have not liked this move so far")
