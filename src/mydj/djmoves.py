"""Ten more moves, the way the DJs in the mined mixes get from one record to the next
(tools/mixlearn, 129 mixes; Ozan, 2026-12-13: "it uses the same transitions").

Most of the pairs in a real library are too far apart in tempo to blend, and before this
MyDJ had only an ease, a filter out and a roll for them, so those took turns. Real DJs reach for
a drop swap, an echo throw, a scratch or a gate there, and ride the pitch fader when the gap is
small enough. Seven of the moves below need no shared beat at all; three are for pairs that do
lock (the tempo ride makes more of them lock).

  no shared beat (any tempo gap)
    drop_swap    A builds toward its own drop, and B's drop hits there instead
    vocal_throw  A's last word is thrown into an echo as its beat stops; B lands under the repeats
    reverse_in   B's first hit, reversed through a reverb, swells up out of A's last beats
    stutter_in   A stops on its line; B's first beat stutters 1, 1/2, 1/4 under an opening filter, then drops
    gate_chop    A's last bar is chopped by a rhythmic gate as its bass drains, B lands on the one
    scratch_out  A's last word is scratched over A's last bar (drums left), B lands on the one
    freeze_wash  A's last beat blooms into a long reverb freeze and B rises under it (chill)
  a shared beat
    ride         a tempo ride: A glides up to 9% to B's tempo over a few phrases, then a real blend
    double_drop  A's drop and B's drop hit together for a few bars, the basslines swap, A goes
    juggle       the last two bars cut between A and B beat by beat, then B keeps the floor
"""
from __future__ import annotations

import numpy as np

from .planner import TransitionPlan

OFF = -10.0
SOLO = ("drop_swap", "vocal_throw", "reverse_in", "stutter_in", "gate_chop", "scratch_out", "freeze_wash")
SYNCED = ("ride", "double_drop", "juggle")
JUGGLE_GAP = 0.02        # most tempo gap a juggle may bridge
ALL = SOLO + SYNCED
# The mined mixes (2,932 real transitions): 40% bass swaps of about 18 s, 23% cuts, 20% eases, and
# loops or effects 0.2%. These are seasoning, not the meal: at most one in GIMMICK_EVERY handovers.
GIMMICKS = ("stutter_in", "gate_chop", "scratch_out", "vocal_throw", "freeze_wash")
GIMMICK_EVERY = 12
# 16 steps per bar, 1 = open. Each one a different groove; the last steps lead into the drop.
GATES = ("1010101011011011", "1101101101101111", "1011010110110101", "1111010111110101",
         "1010110110101111", "1101011011010111")
# Eight beats over the last two bars, A or B; the last beat is always B's.
JUGGLES = ("AABABBAB", "ABABAABB", "AAABABBB", "ABAABABB", "AABBABAB")


def _seed(*xs) -> int:
    """Stable across runs (str hash() is not), so a replan picks the same pattern."""
    import zlib
    return zlib.crc32(repr(tuple(round(float(x), 3) if isinstance(x, (int, float)) else str(x) for x in xs)).encode())


def _last_word(words, vm, t_end: float, t_from: float, beat: float) -> tuple[float, float] | None:
    """(start, length) of the last sung word that ends in [t_from, t_end + 0.15], track seconds.
    From the transcript when there is one, else the last half beat of the last vocal line."""
    if words:
        ws = [w for w in words if t_from <= w.end <= t_end + 0.15 and w.end - w.start >= 0.08]
        if ws:
            w = ws[-1]
            return float(w.start), float(min(w.end - w.start, beat))
    lines = [ln for ln in vm.lines if t_from <= ln.end <= t_end + 0.15]
    if not lines:
        return None
    ln = lines[-1]
    L = float(min(0.5 * beat, ln.end - ln.start))
    if L < 0.08:
        return None
    return float(ln.end - L), L


def solo_cands(c: dict) -> list[TransitionPlan]:
    """The seven no-shared-beat moves for A leaving on bar s and B landing on bar d.
    c carries what plan_move already worked out for the pair (see the call in livemix)."""
    out: list[TransitionPlan] = []
    B = c["BASE"]
    s, d, lab = c["s"], c["d"], c["lab"]
    ta, tb, vmA, vmB, st_a, st_b = c["ta"], c["tb"], c["vmA"], c["vmB"], c["st_a"], c["st_b"]
    beatA, bar_a, t_L = c["beatA"], c["bar_a"], c["t_L"]
    hit = c["hit"]
    base = c["exit_sc"] + c["dsc"] + c["b_sc"]
    kw = dict(entry_label=lab, a_vox_end=c["a_end"], b_vox_on=c["b_on"], a_vox_fade=c["a_fade"])

    def add(tech: str, nbars: int, bonus: float, what: str, extra: dict | None = None) -> None:
        if B.get(tech, OFF) <= OFF:
            return
        sc = B[tech] + base + bonus + c["variety"](tech)
        out.append(TransitionPlan(tech, s, d, nbars, c["r"], 0.0, c["kd"], round(sc, 2),
                                  [c["exit_why"], what, c["dwhy"], c["tempo_why"]], flavor=tech,
                                  extra={"bang": hit, **(extra or {})}, **kw))

    hitw = "first hit" if hit else "drop"
    e_last = float(ta.bar_energy_db[s - 1]) if s - 1 < len(ta.bar_energy_db) else -60.0
    b_e = float(tb.bar_energy_db[d]) if d < len(tb.bar_energy_db) else -60.0

    # drop_swap: A's next bar would start its own chorus or drop; B's hits there instead.
    if (c["b_loud"] and c["a_beat"] and st_a.starts_section(s) and st_a.label(s) in ("chorus", "drop")
            and st_a.label(s - 1) not in ("chorus", "drop") and (hit or lab == "hook")):
        add("drop_swap", 1, 1.5 + (1.0 if hit else 0.0),
            f"A builds into its own {st_a.label(s)}, its bass draining away, and B's {hitw} hits on the one in its place",
            {"air": c["mood"] == "hype"})

    # vocal_throw: a word right at the end of A's line goes into the echo.
    a_end = c["a_end"]
    if c["b_loud"] and hit and c["a_section_end"] and a_end is not None and t_L - 1.5 * beatA <= a_end <= t_L + 0.1 \
            and s - 1 < len(vmA.bar_activity) and vmA.bar_activity[s - 1] >= 0.4:
        w = _last_word(c["words_a"], vmA, a_end, t_L - 2 * beatA, beatA)
        if w is not None:
            add("vocal_throw", 1, 0.8 + (0.7 if hit else 0.0),
                "A's last word is thrown into an echo as its beat stops, the repeats bouncing left and right, "
                f"and B's {hitw} lands under them", {"word": w[0], "word_len": w[1]})

    # reverse_in: B's own first hit, reversed through a reverb, swells out of A's last beats.
    if c["b_loud"] and (hit or b_e >= -4.0) and e_last >= -10.0:
        add("reverse_in", 1, 0.6 + (1.0 if hit else 0.0),
            f"A thins out while B's first hit swells up backwards out of a reverb, and B's {hitw} lands on the one",
            {"swell_beats": 1 if c["mood"] == "hype" else 2})

    # stutter_in: B's first beat stutters in faster and faster, at B's own tempo (A has stopped).
    d_reg = c["regular"](tb, d, min(d + 4, tb.n_bars))
    a_ends = st_a.label(s - 1) in ("outro", "breakdown") or s >= st_a.outro_start
    if (c["b_loud"] and d_reg and st_b.can_loop(d) and hit and b_e >= -6.0 and c["a_section_end"] and a_ends
            and B.get("stutter_in", OFF) > OFF):
        vox_on_one = d < len(vmB.bar_activity) and vmB.bar_activity[d] > 0.3
        add("stutter_in", 1, 0.6 + (1.0 if hit else 0.0),
            "A stops on its line and B's first beat stutters in, 1, 1/2, 1/4, its filter opening, "
            f"then B's {hitw} plays through", {"stems": "inst" if vox_on_one else "full"})

    # gate_chop: A's last bar chopped in a groove by a gate while its bass drains.
    if c["b_loud"] and c["a_beat"] and c["a_tight"] and e_last >= -7.0:
        nb = 1 if (c["mood"] == "hype" or bar_a > 2.2) else 2
        pat = GATES[_seed(ta.fingerprint, tb.fingerprint, s) % len(GATES)]
        b0 = d - nb
        under = (c["locked"] and abs(c["r"] - 1.0) < 1e-6 and b0 >= 0 and c["regular"](tb, b0, d)
                 and not c.get("b_holed") and not c.get("a_holed")   # chopping between a beat and a stop: silence
                 and min(tb.bar_energy_db[b0:d]) >= -9.0 and not c["quiet"](c["lb"], range(b0, d), -11.0))
        if under:
            add("gate_chop", nb, 2.5 + (1.0 if hit else 0.0),
                f"gate swap: A's last {'bar' if nb == 1 else 'two bars'} {'is' if nb == 1 else 'are'} chopped by a "
                f"rhythmic gate and B's beat plays in the gaps, on the same grid, until B's {hitw} takes over on the one",
                {"pat": pat, "under": True, "synced": True})


    # scratch_out: A's last word, scratched over A's last bar with only its beat under it.
    if c["b_loud"] and c["a_beat"] and a_end is not None and t_L - bar_a <= a_end <= t_L + 0.1 \
            and s - 1 < len(vmA.bar_activity) and vmA.bar_activity[s - 1] >= 0.3:
        w = _last_word(c["words_a"], vmA, a_end, t_L - bar_a - beatA, beatA)
        if w is not None:
            style = ("baby", "chirp", "cut")[_seed(ta.fingerprint, s) % 3]
            add("scratch_out", 1, 0.6 + (0.8 if hit else 0.0),
                f"A's last word is scratched over its last bar ({style} scratches), its beat thinning out, "
                f"and B's {hitw} drops on the one", {"word": w[0], "word_len": w[1], "style": style})

    # freeze_wash: the soft one, for chill pairs. A blooms into a long reverb and B rises under it.
    if c["b_lands"] and e_last >= -12.0 and c["a_section_end"]:
        add("freeze_wash", 2, -1.0,
            "A's last beat blooms into a long reverb freeze that hangs in the air while B rises in under it")
    return out


def synced_cands(c: dict) -> list[TransitionPlan]:
    """double_drop and juggle for a pair that locks, A leaving on bar s."""
    out: list[TransitionPlan] = []
    B = c["BASE"]
    s, ta, tb, vmA, vmB, st_a, st_b = c["s"], c["ta"], c["tb"], c["vmA"], c["vmB"], c["st_a"], c["st_b"]
    r, nA = c["r"], ta.n_bars
    regular = c["regular"]
    fit = c["fit"]
    if fit.key_rel == "clash" or abs(r - 1.0) > 1e-6:
        return out          # half or double time: one beat of A is two of B, nothing to cut between
    ride = c.get("ride")    # A rides its tempo over to B's first (livemix: tempo ride)
    hold = abs(ride - 1) * 0.5 if ride else c["hold"]
    rx = {"ride": round(ride, 5)} if ride else {}
    rwhy = f"; A rides its tempo {100 * (ride - 1):+.1f}% over to B's first" if ride else ""
    # double_drop: A's drop or chorus starts on a0 and B's hits with it; A leaves L bars later.
    # Two real drops meeting (Ozan: a guitar-only rock section into chill hip hop "fucked"): both
    # sides need a bass and a beat of their own, and never across a change of genre.
    def drop_like(t, b0: int, b1: int) -> bool:
        bass = np.asarray(t.bar_bass_db[b0:b1], float)
        return bool(len(bass)) and float(np.min(bass)) >= -10.0 and not c["quiet"](c["inst"](t), range(b0, b1), -8.0)
    if (B.get("double_drop", OFF) > OFF and (fit.grade in ("perfect", "good") or ride) and not c.get("switch")
            and c.get("vibe_ok", True)
            and c.get("style_a") != "loose" and c.get("style_b") != "loose"):
        for L in (4, 8):
            a0 = s - L
            if a0 < 0.4 * nA or L * c["bar_a"] > 22.0:
                continue
            if not (st_a.starts_section(a0) and st_a.label(a0) in ("chorus", "drop") and regular(ta, a0, s)):
                continue
            nb = int(round(L / r))
            act_a = float(np.mean(vmA.bar_activity[a0:s]))
            if not drop_like(ta, a0, s):
                continue
            for d, lab in c["drops"].items():
                if d + nb + 1 >= len(tb.downbeats) or not regular(tb, d, d + nb):
                    continue
                if d >= len(tb.bar_energy_db) or tb.bar_energy_db[d] < -6.0:
                    continue
                if not drop_like(tb, d, d + nb):
                    continue
                if abs(float(np.mean(ta.bar_energy_db[a0:s])) - float(np.mean(tb.bar_energy_db[d:d + nb]))) > 3.0:
                    continue        # one drop much bigger than the other: not two drops meeting
                act_b = float(np.mean(vmB.bar_activity[d:d + nb]))
                if min(act_a, act_b) > 0.35:
                    continue                    # two singers at once: no
                dsc, dwhy = c["drop_bonus"](d, lab)
                voice = "a" if act_b <= act_a else "b"
                sc = (B["double_drop"] + c["exit_sc"] + dsc + c["variety"]("double_drop") + 1.0
                      - 10 * hold + (0.5 if fit.grade == "perfect" else 0.0)
                      + (0.5 if st_b.label(d) in ("chorus", "drop") else 0.0))
                out.append(TransitionPlan(
                    "double_drop", a0, d, L, r, round(c["hold"] * 100, 1), c["kd"], round(sc, 2),
                    [c["exit_why"], f"double drop: A's {st_a.label(a0)} and B's {st_b.label(d)} hit together for {L} bars, "
                     "the basslines swap halfway, then A bows out" + (" while A's voice carries on" if voice == "a" else "")
                     + rwhy,
                     dwhy, c["tempo_why"]],
                    entry_label=lab, a_vox_end=c["a_end"], b_vox_on=c["b_on_at"](d), a_vox_fade=c["a_fade"],
                    extra={"drop": d + nb, "voice": voice, "bang": True, **rx}))
    # juggle: the last two bars cut between the two records beat by beat.
    # Only pairs that truly sync: a juggle on a loose pair sounded "not hitting the tempo of the
    # first one" and "not matching for juggle" in 5 of 6 blind pairs (2026-12-18). Same tempo
    # within 2%, no half or double time, keys close enough for A's voice to ride on, tight grids.
    if (B.get("juggle", OFF) > OFF and fit.grade != "poor" and fit.tempo_gap <= JUGGLE_GAP
            and fit.tempo_k == 1.0 and c["kd"] <= 2):
        L, a0 = 2, s - 2
        if a0 >= 0.4 * nA and regular(ta, a0, s, 0.01) and min(ta.bar_energy_db[a0:s]) >= -8.0:
            nb = int(round(L / r))
            for d, lab in c["drops"].items():
                b0 = d - nb
                if b0 < 0 or d + 1 >= len(tb.downbeats) or not regular(tb, b0, d, 0.01):
                    continue
                if min(tb.bar_energy_db[b0:d]) < -8.0 or c["quiet"](c["lb"], range(b0, d), -10.0):
                    continue
                if float(np.mean(vmB.bar_activity[b0:d])) > 0.5:
                    continue        # B's chops play without its voice: a voice-led lead-in would cut in thin
                dsc, dwhy = c["drop_bonus"](d, lab)
                pat = JUGGLES[_seed(ta.fingerprint, tb.fingerprint, s, d) % len(JUGGLES)]
                sc = B["juggle"] + c["exit_sc"] + dsc + c["variety"]("juggle") - 10 * hold
                out.append(TransitionPlan(
                    "juggle", a0, b0, L, r, round(c["hold"] * 100, 1), c["kd"], round(sc, 2),
                    [c["exit_why"], f"beat juggle: the last two bars of beat cut between A and B on the beat ({pat})"
                     + (", A's voice riding over both" if c["kd"] <= 2 else ", A's voice out while the keys clash")
                     + ", then B keeps the floor" + rwhy, dwhy, c["tempo_why"]],
                    entry_label=lab, a_vox_end=c["a_end"], b_vox_on=c["b_on_at"](d), a_vox_fade=c["a_fade"],
                    extra={"drop": d, "pat": pat, **rx}))
    return out


# --------------------------------------------------------------------------- on the timeline

def attach_blend(A, bd, b, p, vmA, vmB, G0: float, G1: float, tm: float, hb: float) -> bool:
    """double_drop and juggle, once livemix.attach has placed B. Returns True if handled."""
    from .livemix import _hand_voice
    tech, span, eps = p.technique, G1 - G0, 0.004
    if tech == "double_drop":
        # Both drops hit on G0 (a little under full each, so the sum does not slam the limiter),
        # A keeps the bass to the middle bar line, then B's takes over and A bows out on the last beat.
        beat_g = span / (4 * p.length_bars)
        A.add_env("gain", [(G0 - 0.05, 1.0), (G0, 0.8), (G1 - beat_g, 0.8), (G1, 0.0)])
        lead = min(0.9, max(0.5, 2 * beat_g))                  # B's run-up, faded in under A
        bd.in_start = max(0.0, float(bd.to_track(G0 - lead)))
        bd.add_env("high", [(G0 - lead, 0.5), (G0, 1.0)])
        A.add_env("low", [(tm - hb, 1.0), (tm + hb, 0.0)])
        A.add_env("mid", [(tm, 1.0), (G1, 0.55)])
        bd.add_env("gain", [(G0 - lead, 0.0), (G0 - 0.5 * lead, 0.25), (G0 - eps, 0.55), (G0, 0.8), (tm, 0.85),
                            (G1 - beat_g, 0.9), (G1, 1.0)])
        bd.add_env("low", [(tm - hb, 0.0), (tm + hb, 1.0)])
        A.in_end = float(A.to_track(G1)) + 0.01
        if p.extra.get("voice") == "a":
            _hand_voice(A, bd, vmA, vmB, p.a_vox_end, G1, fade_a=True)
        else:
            # B sings over both drops: A's voice (little of it) gives way on the one.
            A.add_env("vox", [(G0 - 0.12, 1.0), (G0, 0.0)])
            _hand_voice(A, bd, vmA, vmB, p.a_vox_end, G0, fade_a=False)
        return True
    if tech == "juggle":
        pat = p.extra.get("pat", JUGGLES[0])
        beat_g = span / len(pat)
        f = min(0.03, 0.12 * beat_g)            # a short crossfade per switch ("a bit of fade in between")
        ga, gb = [(G0 - f, 1.0)], [(G0 - f, 0.0)]
        state = "A"
        for k, ch in enumerate(pat):
            t = G0 + k * beat_g
            if ch != state:
                ga += [(t - f, 1.0 if state == "A" else 0.0), (t, 1.0 if ch == "A" else 0.0)]
                gb += [(t - f, 1.0 if state == "B" else 0.0), (t, 1.0 if ch == "B" else 0.0)]
                state = ch
        ga += [(G1 - f, 1.0 if state == "A" else 0.0), (G1, 0.0)]
        gb += [(G1 - f, 1.0 if state == "B" else 0.0), (G1, 1.0)]
        if A.use_stems and bd.use_stems:
            # Only the beats trade places. Cutting whole records also chopped A's rapper mid word
            # (2026-12-18: "if vocal of first song was separated and didn't get cut while beat
            # juggles it would've been perfect"). A's voice rides over both beats when its key
            # sits with B's; when the keys clash it steps out and the juggle is beats alone.
            A.add_env("inst", ga)
            bd.add_env("inst", gb)
            A.add_env("gain", [(G1 - f, 1.0), (G1, 0.0)])
            bd.add_env("gain", [(G0 - f, 0.0), (G0, 1.0)])
            if p.key_distance > 2:
                A.add_env("vox", [(G0 - 0.12, 1.0), (G0, 0.0)])
        else:
            A.add_env("gain", ga)
            bd.add_env("gain", gb)
        bd.add_env("vox", [(G0, 0.0)])          # B's lead-in is chopped as a beat; its voice waits
        A.in_end = float(A.to_track(G1)) + 0.01
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, G1 + 0.02, fade_a=False)
        return True
    return False


def attach_solo(A, b, p, vmA, vmB, make_b, t_L: float, src1: float, bar_a_g: float, beat_b_g: float):
    """The seven no-shared-beat moves. Returns (B's deck, transition start, end) or None."""
    from .livemix import PRE, TAIL, _fade_a_before, _hand_voice, _vox_floor
    from .render import Loop, Platter

    tech = p.technique
    if tech not in SOLO:
        return None
    a = A.ta
    d = p.b_start_bar
    drop = float(b.downbeats[d])
    beat_a_g = bar_a_g / 4
    eps = 0.004

    def voice(bd, t_at: float, earliest: float | None = None, pickup: bool = True) -> None:
        a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else t_at - 2 * beat_a_g
        b_from = max(t_at - 1.5 * beat_b_g, a_end_g + 0.1) if earliest is None else max(earliest, a_end_g + 0.1)
        if p.b_vox_on is not None:
            if (pickup and earliest is None and p.b_vox_on < drop - 0.05
                    and float(bd.to_global(p.b_vox_on)) > a_end_g + 0.1):
                bd.in_start = max(0.0, p.b_vox_on - 0.05)        # B's pickup leads into its drop
                bd.add_env("inst", [(t_at - 0.005, 0.0), (t_at, 1.0)])
            b_from = max(b_from, _vox_floor(bd, b, p))
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=False)

    if tech == "drop_swap":
        # The build: A's bass drains over its last two beats and its top lifts, the way a
        # producer empties the bar before a drop. In hype the room gets half a beat of air
        # (a wash of A's last beat fills it), then B's drop.
        air = 0.25 * beat_a_g if (p.extra.get("air") and p.extra.get("bang")) else 0.0
        t_cut = t_L - air
        A.add_env("low", [(t_L - 2 * beat_a_g, 1.0), (t_L - 0.5 * beat_a_g, 0.55), (t_cut, 0.4)])
        A.add_env("high", [(t_L - 2 * beat_a_g, 1.0), (t_cut, 1.15)])
        A.add_env("gain", [(t_cut - 0.005, 1.0), (t_cut + TAIL, 0.0)])
        A.echo = (t_cut, beat_a_g, "wash")
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        _fade_a_before(A, vmA, p.a_vox_end, t_cut)
        voice(bd, t_L)
        return bd, t_L - 2 * beat_a_g, t_L + beat_a_g

    if tech == "vocal_throw":
        ws, wl = float(p.extra["word"]), float(p.extra["word_len"])
        A.add_env("low", [(t_L - beat_a_g, 1.0), (t_L, 0.4)])
        A.add_env("gain", [(t_L - 0.005, 1.0), (t_L + TAIL, 0.0)])
        t_w = float(A.to_global(ws))
        A.platters.append(Platter("throw", t_w, 8 * beat_b_g, ws, "vox", beat=beat_b_g, amp=wl, gain=0.9))
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        voice(bd, t_L, earliest=t_L + beat_b_g)              # B's voice waits for the first repeat
        return bd, t_L - beat_a_g, t_L + 2 * beat_b_g

    if tech == "reverse_in":
        Lr = float(p.extra.get("swell_beats", 2)) * beat_b_g
        Lr = min(Lr, 0.9 * bar_a_g)
        A.add_env("low", [(t_L - Lr, 1.0), (t_L, 0.2)])
        A.add_env("gain", [(t_L - Lr, 1.0), (t_L - 0.01, 0.7), (t_L + 0.01, 0.0)])
        A.in_end = src1 + 0.02
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        bd.platters.append(Platter("reverse", t_L - Lr, Lr, drop, "full", beat=beat_b_g, gain=0.9))
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        voice(bd, t_L, pickup=False)
        return bd, t_L - Lr, t_L

    if tech == "stutter_in":
        # A finishes its line and leaves with its bass drained and a wash of its last beat; B's
        # first beat repeats at B's own tempo, faster each time, its filter opening, then plays on.
        bar_b_g = 4 * beat_b_g
        t_D = t_L + bar_b_g
        f0 = t_L - min(2 * bar_a_g, 4.5)
        A.add_env("high", [(f0, 1.0), (t_L - beat_a_g, 0.5), (t_L, 0.3)])
        A.add_env("low", [(f0 + 0.5 * (t_L - f0), 1.0), (t_L, 0.5)])
        A.add_env("gain", [(t_L - 2 * beat_a_g, 1.0), (t_L - 0.01, 0.75), (t_L + 0.5 * beat_a_g, 0.0)])
        A.in_end = src1 + 0.5 * beat_a_g + 0.01
        A.echo = (t_L, beat_a_g, "wash")
        bd = make_b(drop, t_D, drop)
        beat_tr = 60.0 / b.bpm
        pat = [beat_b_g] * 2 + [beat_b_g / 2] * 2 + [beat_b_g / 4] * 4
        lp = Loop(drop, drop + beat_tr, p.extra.get("stems", "full"), t_L, pat, beat_b_g)
        lp.hp = [(t_L, 0.75), (t_D - beat_b_g, 0.35), (t_D, 0.0)]
        bd.loops.append(lp)
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        voice(bd, t_D, earliest=t_D + 0.02)
        return bd, t_L, t_D

    if tech == "gate_chop":
        nb = max(1, int(p.length_bars))
        # A tempo ramp or a slightly uneven grid can make the two bars different lengths.
        s = p.a_start_bar
        bars = A.to_global(a.downbeats[s - nb:s + 1])
        t0 = float(bars[0])
        steps = np.diff(bars) / 16
        r = min(0.004, 0.2 * min(steps))
        pat = "10" * 8 * (nb - 1) + p.extra.get("pat", GATES[0])     # 8ths first, then the groove
        pat = pat[:-2] + "11"                                          # the last eighth runs into the drop
        off = 0.3                                                      # -10 dB: chopped, never a hole
        pts = [(t0 - r, 1.0)]
        for k, ch in enumerate(pat):
            bar, slot = divmod(k, 16)
            step = float(steps[bar])
            t = float(bars[bar]) + slot * step
            v = 1.0 if ch == "1" else off
            pts += [(t, v), (t + step - r, v)]
        pts += [(t_L - 0.002, 1.0 if pat[-1] == "1" else off), (t_L + TAIL, 0.0)]
        if p.extra.get("under"):
            # Gate swap: B's lead-in bars play in A's gaps on the same grid (bass and voice held),
            # so the floor is never empty and B is already there when its drop takes over.
            pts = [(t, 0.12 if v < 1.0 else 1.0) for t, v in pts]
            A.add_env("gain", pts)
            A.add_env("low", [(t0, 1.0), (t_L - beat_a_g, 0.7), (t_L, 0.5)])
            bd = make_b(drop, t_L, float(b.downbeats[max(0, d - nb)]))
            # Match B's lead-in to the same bar lines. Keep its tempo map after the drop.
            lead = b.downbeats[d - nb:d + 1]
            shift = t0 - float(bd.to_global(lead[0]))
            bd.anchors = ([(t, g + shift) for t, g in bd.anchors if t < lead[0]]
                          + [(float(t), float(g)) for t, g in zip(lead, bars)]
                          + [(t, g) for t, g in bd.anchors if t > drop])
            bg = [(t0 - r, 0.0)] + [(t, 0.0 if v >= 1.0 else 0.8) for t, v in pts[1:-2]] + [(t_L - 0.004, 0.8), (t_L, 1.0)]
            bd.add_env("gain", bg)
            bd.add_env("low", [(t_L - 0.004, 0.0), (t_L, 1.0)])
            bd.add_env("vox", [(t_L - 0.004, 0.0), (t_L, 1.0)])
            _hand_voice(A, bd, vmA, vmB, p.a_vox_end, t_L + 0.02, fade_a=False)
            return bd, t0, t_L
        A.add_env("gain", pts)
        A.add_env("low", [(t0, 1.0), (t_L - beat_a_g, 0.6), (t_L, 0.4)])
        A.echo = (t_L, beat_a_g, "wash")
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        voice(bd, t_L)
        return bd, t0, t_L

    if tech == "scratch_out":
        ws, wl = float(p.extra["word"]), float(p.extra["word_len"])
        t_S = t_L - bar_a_g
        t_cut = max(t_S, min(float(A.to_global(ws)), t_L - 0.5 * bar_a_g))
        A.add_env("vox", [(t_cut - 0.01, 1.0), (t_cut, 0.0)])
        A.add_env("low", [(t_S, 1.0), (t_L, 0.35)])
        A.add_env("mid", [(t_S, 1.0), (t_L, 0.6)])
        A.add_env("gain", [(t_L - 0.005, 1.0), (t_L + TAIL, 0.0)])
        A.platters.append(Platter("scratch", t_cut, t_L - t_cut, ws - 0.02, "vox", beat_a_g,
                                  amp=float(min(0.25, max(0.12, wl))), gain=1.0, style=p.extra.get("style", "baby")))
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        voice(bd, t_L, earliest=t_L + 0.02)
        return bd, t_S, t_L

    if tech == "freeze_wash":
        t0 = t_L - 2 * beat_a_g
        A.add_env("gain", [(t0, 1.0), (t_L - 0.01, 0.75), (t_L + 0.02, 0.0)])
        A.add_env("high", [(t0, 1.0), (t_L, 0.6)])
        A.echo = (t_L, beat_a_g, "freeze")
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        bd.add_env("gain", [(t_L - PRE, 0.6), (t_L + 2 * beat_b_g, 0.85), (t_L + 4 * beat_b_g, 1.0)])
        bd.add_env("low", [(t_L - eps, 0.3), (t_L + 4 * beat_b_g, 1.0)])
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        voice(bd, t_L, earliest=t_L + 2 * beat_b_g)
        return bd, t0, t_L + 4 * beat_b_g
    return None
