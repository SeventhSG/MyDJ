"""New mixing rules from 36 mixes the owner rated (2026-12-30), behind one switch, ON by default.

    .venv/Scripts/python.exe -m mydj.newmoves off       (or on, or status)

With the switch off, no rule here runs and the plans are exactly the ones from before. The switch
is read again for every plan, so it needs no restart; a set that is already planned keeps its plan
until it is built again. MYDJ_NEW_MOVES=1 or 0 in the environment wins over the switch (tools).

What it changes:
  1. phrase blends  rap, folk, pop and club pairs on one beat may blend for a whole 8 bars at any
                    tempo (up to PHRASE_S). 8 bars at 90 BPM last 21 s, so those songs only ever
                    got 4 bars, and no bass swap. 24 of the 36 mixes run 8 bars.
  2. bass out       every other blend gives the bass to B on the first beat, with A's music riding
                    on without it, instead of a swap in the middle.
  3. voice in       where B sings right through its drop, its voice comes in with the switch, not
                    two seconds after it.
  4. endings        a blend of 4 bars or more gets one of three touches, never the same twice in
                    a row: A thins out to its top end, B opens up from muffled, or A's last beat
                    echoes a few times under B.

None of it touches a pair whose keys clash: in the owner's blind test (2026-12-30, new 5, old 2)
the only two pairs the new rules lost were the only two with clashing keys.
"""
from __future__ import annotations

import os
from pathlib import Path

FAMILIES = ("rap", "folk", "pop", "club")
PHRASE = 8                # bars
PHRASE_S = 22.5           # longest such blend (8 bars at 86 BPM)
TECHS = ("blend", "filter_swap", "bass_swap")
TOUCHES = ("thin", "open", "echo")
DRUMS_OK = 0.25           # two beats that agree less than this do not ride together for 8 bars
GAP_DB = 8.0              # a bar of B with a gap this far under its usual one: A must not thin out over it
BASS_THERE_DB = -12.0     # B carries its own bass from the first beat of the blend


def flag() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "new-moves.off"


def on() -> bool:
    env = os.environ.get("MYDJ_NEW_MOVES")
    return env == "1" if env in ("0", "1") else not flag().exists()


def keys_fit(fit) -> bool:
    return fit.key_rel != "clash"


def voice_at(bd, vmB, d: int, a_end_g: float, b_from: float, p) -> float | None:
    """When B's voice should open if it sings through its drop (bar d) and would be held back past
    it: at its last breath in the bar before, as a lead-in, or else on the drop itself. None: the
    usual rule is fine, or A is still singing."""
    import numpy as np
    from .livemix import _open_voice

    b = bd.ta
    drop = float(bd.to_global(b.downbeats[d]))
    j = b.bar_beat_index(d)
    act = vmB.beat_activity[j:j + 4]
    if a_end_g + 0.1 > drop or not len(act) or float(np.mean(act)) < 0.6:
        return None
    keep = list(bd.env["vox"])
    late = _open_voice(bd, vmB, b_from) > drop + 0.1
    bd.env["vox"] = keep
    if not late:
        return None
    lo = max(a_end_g + 0.1, float(bd.to_global(b.downbeats[max(0, d - 1)])))
    lead = [g for g in (float(bd.to_global(x)) for x in vmB.breaks) if lo <= g <= drop]
    p.reasons.append("B sings through its drop: its voice comes in with the switch")
    return max(lead, default=drop)


def lengths(have: list, fit, fam_a, fam_b, soft: bool, bar_s: float, most_s: float = PHRASE_S) -> list:
    """The extra blend lengths a pair on one beat gets: (bars, moves)."""
    if soft or fam_a not in FAMILIES or fam_b not in FAMILIES or fit.grade == "poor" or not keys_fit(fit):
        return []
    out = []
    offered = {(n, t) for n, techs in have for t in techs}
    techs = tuple(t for t in TECHS if (PHRASE, t) not in offered)
    if techs and PHRASE * bar_s <= most_s:
        out.append((PHRASE, techs))
    return out


def rides(ta, tb, a0: int, b0: int, bars: int) -> bool:
    """Whether the two drum patterns agree enough for a blend this rule made longer."""
    from .taste import groove
    g = groove(ta, tb, a0, b0, bars)
    return g is None or g >= DRUMS_OK


def gap(floor, b0: int, d: int) -> bool:
    """B breathes somewhere in bars b0..d (often right before its drop)."""
    import numpy as np
    if floor is None or not len(floor[b0:d]):
        return False
    return float(np.min(floor[b0:d])) < float(np.median(floor)) - GAP_DB


def bass_out(history, tb, b0: int, d: int, inst, floor=None) -> bool:
    """Every other blend: A's bass goes on the first beat, if B's beat (inst: its level
    without the voice, which waits for A's) brings its own from there on."""
    from .levels import quiet
    last = next((p for p in reversed(history) if p.technique in ("blend", "bass_swap")), None)
    if last is not None and last.extra.get("bass") == "out":
        return False
    low = tb.bar_bass_db[b0:d]
    return b0 >= 0 and d > b0 and len(low) == d - b0 and min(low) >= BASS_THERE_DB and not quiet(inst, range(b0, d), -10.0) \
        and not gap(floor, b0, d)


def pick_touch(p, history, seed: str, floor=None) -> str | None:
    """The touch a blend gets: seeded by the pair, and never the last blend's one again."""
    import zlib

    if p.technique not in ("blend", "bass_swap") or p.length_bars < 4:
        return None
    last = next((h.extra["touch"] for h in reversed(history) if h.extra.get("touch")), None)
    breathes = gap(floor, int(p.b_start_bar), int(p.extra["drop"]))
    free = [t for t in TOUCHES if t != last and not (t == "thin" and breathes)]
    p.extra["b_breathes"] = breathes
    return free[zlib.crc32(seed.encode()) % len(free)] if free else None


def attach_touch(A, bd, p, G0: float, G1: float, beat: float) -> None:
    """Redraw the bands the touch needs, once the blend is on the timeline."""
    kind, span = p.extra.get("touch"), G1 - G0

    def redraw(deck, name: str, pts) -> None:
        deck.env[name] = [q for q in deck.env[name] if q[0] < G0 - 0.01]
        deck.add_env(name, pts)

    if p.technique == "blend" and p.length_bars > 4 and p.extra.get("bass") != "out":
        # A long blend holds A to the bar line too, thinned by its bands: B often breathes on the
        # beat before its drop, and A faded away by then left nothing playing.
        from .livemix import _power_curve
        redraw(A, "gain", _power_curve(G1 - 0.5 * beat, G1 + beat, rising=False))
        A.in_end = float(A.to_track(G1 + beat)) + 0.01
    if p.extra.get("b_breathes") and p.technique == "blend":
        # B stops for a moment before its drop: A keeps its body to carry the room over it.
        redraw(A, "mid", [(G0, 1.0), (G0 + 0.5 * span, 0.8), (G1, 0.8)])
        redraw(A, "high", [(G0, 1.0), (G1, 0.8)])
    if kind == "thin":
        tm = G0 + 0.5 * span
        v = _at(A.env["mid"], tm)
        redraw(A, "mid", [(G0, 1.0), (tm, v), (G1, 0.15)])
        redraw(A, "high", [(G0, 1.0), (G1, 1.0)])
        p.reasons.append("A thins out to its top end over the second half")
    elif kind == "open":
        redraw(bd, "high", [(G0, 0.05), (G0 + 0.25 * span, 0.3), (G0 + 0.5 * span, 1.0)])
        redraw(bd, "mid", [(G0, 0.35), (G0 + 0.25 * span, 0.7), (G0 + 0.5 * span, 1.0)])
        p.reasons.append("B starts muffled and opens up over the first half")
    elif kind == "echo":
        A.echo = (G1, beat, "cut")
        p.reasons.append("A's last beat echoes a few times under B")


def _at(pts, t: float) -> float:
    import numpy as np
    return float(np.interp(t, [q[0] for q in pts], [q[1] for q in pts])) if pts else 1.0


def attach_bass_out(A, bd, G0: float, G1: float, beat: float, clash: bool) -> None:
    """B comes in with its bass as A's goes, over one beat; A plays on without it and stops on
    the bar line. The two sets of mids give way a little, more so when the keys clash."""
    from .livemix import _power_curve

    span = G1 - G0
    A.add_env("low", [(G0, 1.0), (G0 + beat, 0.0)])
    A.add_env("mid", [(G0, 1.0), (G0 + 2 * beat, 0.7 if clash else 0.85), (G0 + 0.5 * span, 0.7 if clash else 0.85),
                      (G1, 0.45 if clash else 0.65)])
    A.add_env("gain", _power_curve(G1 - 0.5 * beat, G1 + beat, rising=False))
    A.in_end = float(A.to_track(G1 + beat)) + 0.01
    bd.add_env("gain", [(G0, 0.0), (G0 + 0.01, 0.6), (G0 + 2 * beat, 0.9), (G1 - beat, 0.9), (G1, 1.0)])
    bd.add_env("mid", [(G0, 0.5 if clash else 0.7), (G0 + 0.5 * span, 0.75 if clash else 0.9), (G1, 1.0)])


def main(argv: list[str]) -> int:
    want = argv[0] if argv else "status"
    if want not in ("on", "off", "status"):
        print("use: python -m mydj.newmoves on | off | status")
        return 2
    if want == "off":
        flag().parent.mkdir(parents=True, exist_ok=True)
        flag().touch()
    elif want == "on":
        flag().unlink(missing_ok=True)
    print(f"new mixing is {'ON' if on() else 'OFF'}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
