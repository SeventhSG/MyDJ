"""What the listener's thumbs say about a handover: a small model fitted on every vote there is
(tools/fit_taste.py writes data/taste_model.json).

230 votes over two engines, 2026-12-10 to 31. The hand-written scores did not predict them (AUC
0.53), the audio judge a little (0.62), this model best on votes it had not seen (about 0.69). It
knows only a few plain facts, because more of them did worse on held out votes: which family the
move is from, a wide tempo gap, clashing keys, major against minor. No file: no opinion.
In a blind test on songs it was not tuned on it won 7 to 1 (2026-12-31).

ON by default. The switch is read again for every plan, no restart needed:
    .venv/Scripts/python.exe -m mydj.tastemodel off       (or on, or status)
Off, the plans are exactly the ones from before. MYDJ_TASTE=1 or 0 in the environment wins (tools).
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).parent / "data" / "taste_model.json"
VERSION = 1
GAIN = 6.0               # planner points per unit of log odds
CAP = 6.0                # most it moves one candidate
FAR = 0.16
FAMILY = {"blend": "long", "mashup": "long", "trade": "long", "bass_swap": "long", "filter_swap": "long",
          "drums_in": "long", "drum_bridge": "long", "ride": "long",
          "vocal_over_loop": "loop", "lyric_loop": "loop", "bend": "loop", "loop_roll": "loop",
          "roll_drop": "roll", "ease": "soft", "filter_out": "soft", "fade": "soft", "freeze_wash": "soft",
          "filter_echo": "soft"}          # the rest are tricks: scratch out, gate chop, throws, juggles
FACTS = ("far", "clash", "modes")
FAMILIES = ("long", "loop", "roll", "soft", "trick")


def flag() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "taste-model.off"


def on() -> bool:
    env = os.environ.get("MYDJ_TASTE")
    return env == "1" if env in ("0", "1") else not flag().exists()


def family(move: str) -> str:
    return FAMILY.get(move, "trick")


def facts(ta, tb) -> list[float]:
    from .compat import key_relation, tempo_gap

    return [float(tempo_gap(ta.bpm, tb.bpm)[0] >= FAR), float(key_relation(ta, tb)[0] == "clash"),
            float(ta.key_mode != tb.key_mode)]


@lru_cache(maxsize=1)
def load() -> dict | None:
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        ok = d.get("version") == VERSION and set(d["pair"]) == set(FACTS) and set(d["move"]) == set(FAMILIES)
        return d if ok else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def adjust(cands) -> None:
    """Move each candidate by how its family has been liked. The pair is the same for all of them."""
    d = load() if on() else None
    if not d:
        return
    for p in cands:
        w = max(-CAP, min(CAP, GAIN * d["move"][family(p.technique)]))
        p.score += w
        if abs(w) >= 1.5:
            p.reasons.append(f"listening votes {'favour' if w > 0 else 'go against'} this kind of handover ({w:+.1f})")


def main(argv: list[str]) -> int:
    word = argv[0] if argv else "status"
    if word == "off":
        flag().parent.mkdir(parents=True, exist_ok=True)
        flag().touch()
    elif word == "on":
        flag().unlink(missing_ok=True)
    elif word != "status":
        print("use: python -m mydj.tastemodel on | off | status")
        return 2
    print(f"taste model is {'ON' if on() else 'OFF'}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
