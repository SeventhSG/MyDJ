"""Filter Echo (2026-12-30): the outgoing song is filtered away, its last beat echoes three times
as it fades, one to two seconds of complete silence, then the next song starts in full.

    .venv/Scripts/python.exe -m mydj.filterecho off       (or on, or status)

ON by default, and independent of newmoves. It takes the place of a filter_out the planner has
already picked, and only where the next song opens strongly; at least EVERY handovers lie between
two of them. With the switch off nothing here runs and plans are exactly as before. The switch is
read for every plan; a set already planned keeps its plan. MYDJ_FILTER_ECHO=1 or 0 wins (tools).
"""
from __future__ import annotations

import os
from pathlib import Path

MOVE = "filter_echo"
EVERY = 4                 # handovers with another move between two Filter Echoes
REPEATS = 3
SILENCE_S = 1.5           # aimed at; the real one is the nearest whole number of beats (1 to 2 s)


def flag() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "filter-echo.off"


def on() -> bool:
    env = os.environ.get("MYDJ_FILTER_ECHO")
    return env == "1" if env in ("0", "1") else not flag().exists()


def strong_opening(tb, vmB, d: int) -> bool:
    """B's bar d can break a silence: a first big hit that the next bar holds, not mid word."""
    from .livemix import BANG_DB, bang

    e = tb.bar_energy_db
    if bang(tb, d) < BANG_DB or d + 1 >= len(e) or e[d + 1] < -6.0:
        return False
    t = float(tb.downbeats[d])
    pick = 0.375 * float(tb.downbeats[d + 1] - tb.downbeats[d]) if d + 1 < len(tb.downbeats) else 0.05   # a pickup into the bar is sung whole, before the beat (attach)
    return not any(ln.start < t - pick and ln.end > t + 0.1 for ln in (vmB.lines if vmB else []))


def take_over(p, ta, tb, vmB, history, mood: str) -> None:
    """Turn a picked filter_out into a Filter Echo where it fits."""
    from .ratings import move_bias, pair_vote

    if (p.technique != "filter_out" or any(h.technique == MOVE for h in history[-EVERY:])
            or not strong_opening(tb, vmB, int(p.b_start_bar))
            or pair_vote(ta.fingerprint, tb.fingerprint, MOVE) < 0 or move_bias(MOVE, mood) <= -1.0):
        return
    p.technique = p.flavor = MOVE
    p.reasons = [w for w in p.reasons if not w.startswith("A's low end drains away")]
    p.reasons.append("A is filtered away, its last beat echoes three times, then a moment of silence before B hits")


def attach(A, p, vmA, make_b, drop: float, t_L: float, bar_g: float, beat_b_g: float):
    """A ends on t_L; three echoes, a beat apart; silence in whole beats of A; B on its drop."""
    from .livemix import PRE, _fade_a_before

    beat = bar_g / 4
    F = p.length_bars * bar_g
    t0 = t_L - F
    A.add_env("low", [(t0, 1.0), (t0 + 0.5 * F, 0.35), (t_L - beat, 0.0)])
    A.add_env("mid", [(t0, 1.0), (t0 + 0.5 * F, 0.85), (t_L, 0.4)])
    A.add_env("gain", [(t_L - 0.005, 1.0), (t_L + 0.01, 0.0)])
    _fade_a_before(A, vmA, p.a_vox_end, t_L)
    A.in_end = float(A.to_track(t_L + 0.01))
    A.echo = (t_L, beat, "three")
    quiet = max(1, round(SILENCE_S / beat)) * beat
    t_B = t_L + REPEATS * beat + quiet
    p.extra["added_s"] = t_B - t_L
    p.extra["silence"] = [t_L + REPEATS * beat, t_B - PRE]
    bd = make_b(drop, t_B, max(0.0, drop - PRE))
    if p.b_vox_on is not None and drop - 1.6 * beat_b_g <= p.b_vox_on < drop - 0.05:
        bd.in_start = max(0.0, p.b_vox_on - 0.05)             # B's pickup breaks the silence, its beat follows
        bd.add_env("inst", [(t_B - 0.005, 0.0), (t_B, 1.0)])
        p.extra["silence"][1] = float(bd.to_global(bd.in_start))
    return bd, t0, t_B + beat_b_g


def main(argv: list[str]) -> int:
    want = argv[0] if argv else "status"
    if want not in ("on", "off", "status"):
        print("use: python -m mydj.filterecho on | off | status")
        return 2
    if want == "off":
        flag().parent.mkdir(parents=True, exist_ok=True)
        flag().touch()
    elif want == "on":
        flag().unlink(missing_ok=True)
    print(f"Filter Echo is {'ON' if on() else 'OFF'}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
