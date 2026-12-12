"""Thumbs up and thumbs down on transitions, and what the planner learns from them.

Votes are stored one per line in %LOCALAPPDATA%/MyDJ/ratings.jsonl:
    {"t": unix time, "a": fingerprint, "b": fingerprint, "move": technique, "mood": name, "vote": 1 | -1 | 0}
A later vote on the same pair, move and mood replaces the earlier one; 0 takes a vote back.

The planner reads two things from them:
- a move's standing: every vote on that move counts (full weight in the same mood, half in another,
  and recent votes more: a vote's weight halves every HALF_LIFE_D days, since the engine changes
  between listens), shrunk towards zero so one vote nudges and many votes push (at most +-2.5);
- a pair's memory: a thumbs down on this exact pair and move keeps it from being repeated,
  a thumbs up makes it likely again.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

MOVE_CAP = 2.5          # most a move's standing can add or take away
PAIR_DOWN = -8.0        # this pair with this move was voted down: almost never again
PAIR_UP = 3.0
HALF_LIFE_D = 4.0       # days for an old vote to count half

_lock = threading.Lock()
_memo: tuple[float, dict] | None = None


def ratings_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "ratings.jsonl"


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
                elif v in (1, -1):
                    votes[key] = (v, t)
    except OSError:
        return {}
    _memo = (m, votes)
    return votes


def record(a: str, b: str, move: str, mood: str, vote: int) -> dict:
    """Store a vote (1, -1, or 0 to take it back). Returns the move's new standing."""
    if vote not in (1, 0, -1):
        raise ValueError("vote must be 1, 0 or -1")
    f = ratings_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"t": round(time.time()), "a": a, "b": b, "move": move, "mood": mood, "vote": vote})
    with _lock, f.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return {"move": move, "standing": round(move_bias(move, mood), 2), "votes": count(move)}


def count(move: str) -> dict:
    up = down = 0
    for (_, _, mv, _), (v, _t) in _load().items():
        if mv == move:
            up += v > 0
            down += v < 0
    return {"up": up, "down": down}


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


def pair_vote(a: str, b: str, move: str) -> int:
    """The latest vote on this exact pair and move in any mood (0 if none)."""
    v = [x for (pa, pb, mv, _), (x, _t) in _load().items() if pa == a and pb == b and mv == move]
    return v[-1] if v else 0


def adjust(cands, a_fp: str, b_fp: str, mood: str) -> None:
    """Add the listener's votes to each candidate move's score, with a reason when they matter."""
    if not _load():
        return
    for p in cands:
        mb = move_bias(p.technique, mood)
        pv = pair_vote(a_fp, b_fp, p.technique)
        p.score += mb + (PAIR_DOWN if pv < 0 else PAIR_UP if pv > 0 else 0.0)
        if pv < 0:
            p.reasons.append("you gave this exact mix a thumbs down before")
        elif pv > 0:
            p.reasons.append("you gave this exact mix a thumbs up before")
        elif abs(mb) >= 0.5:
            p.reasons.append("you have liked this move" if mb > 0 else "you have not liked this move so far")
