"""v5: a live-DJ timeline. Seamless blends first, tricks as seasoning.

Tempo, the way a DJ with a pitch fader does it:
  - At each transition both songs play at one shared tempo (the geometric middle of the
    two), so beats lock and a blend can run as long as it needs with no drift.
  - Between transitions, while a song plays on its own, its tempo drifts slowly from the
    incoming shared tempo to the outgoing one over a minute or more. Nothing ever
    changes speed during a transition.
  - If two songs are too far apart (each would move more than MAX_HOLD), they are not
    beatmatched: the move is a trick (loop or echo) and each keeps its own tempo.

Moves (scored, with a variety rule so the set is a mix of everything):
  blend            4 to 8-bar EQ blend (by mood), bass swap on the middle bar line.
  mashup           A's beat drops out and A's rapper finishes over B's beat.
  vocal_over_loop  A's beat loops while B's rapper starts over it; B's beat drops.
  loop_roll        A's last bar loops and rolls shorter into B's drop (spice).
  echo_out         A's last word echoes, B drops (spice, or for big tempo gaps).
  lyric_loop       a clean line of A's loops over B's beat, is scratched or spun back,
                   then B's rapper comes in.
  scratch_in       B's first word is scratched in over A's last bar, then B drops.
  spinback         A is grabbed and thrown backwards, B slams in.
  brake            A's turntable is stopped and winds down, B drops.

Voices: two never overlap, no line is cut or started halfway, and a vocal stem is only
silenced right before the next voice needs the space (so ad-libs are not cut early).
"""

from __future__ import annotations

import math
from dataclasses import replace
from functools import cache

import numpy as np

from .keys import camelot_distance
from .planner import TransitionPlan, _section_starts, tempo_relation
from .planner_vocal import TrackContext, _a_stop, _b_vox_on, _crossing_line
from .tricks import MAX_LOOP_STRETCH, MAX_VOCAL_LOOP_STRETCH, _bar_len, _loop_unit, next_vox_start

TAIL = 0.06              # an outgoing beat cut on the drop rings on this long, fading (no hole)
PRE = 0.03               # an incoming song starts this early, so its first kick is already rising
MAX_HOLD = 0.04          # most a song is held off its own tempo at a transition
LOOPS = ("loop_roll", "vocal_over_loop", "bend", "stutter_in", "gate_chop")   # loops are seasoning: rationed together
MAX_BEND = 0.10          # most a looped bar is slowed toward the next song (subtle, pitch-fader range; big bends sound bad)
MAX_BEND_UP = 0.0       # no speed-up bends: they sounded bad in listening tests
# Loop passes a bend can use: (beats of A per beat of B, A beats per pass, B bars per pass).
# The even relations bend a bar or two of A all the way to B's tempo (a slowdown or a
# speed-up); 3:2 and 2:3 loop six or eight beats of A that already last one or three of
# B's bars, for pairs too far apart to bend (140 into 90 BPM).
BEND_UNITS = ((1.0, 4, 1), (1.0, 8, 2), (2.0, 8, 1), (0.5, 4, 2), (1.5, 6, 1), (2.0 / 3.0, 8, 3))
HANDS = ("spinback", "brake", "scratch_in", "scratch_out")                # turntable moves: rationed together
OFF_SCORE = -10.0        # a move whose base score is at or below this is switched off for the mood
# Score change per move where the set switches genre.
GENRE_SWITCH = {"filter_swap": 1.0, "blend": -0.5, "mashup": -5.0,
                "lyric_loop": -1.5, "vocal_over_loop": -1.5, "loop_roll": 0.5, "roll_drop": 1.0,
                "drums_in": 0.5, "trade": -1.0, "drum_bridge": 1.0, "acapella_drop": 1.0,
                "ease": 0.5, "bass_swap": -1.0, "filter_out": 0.5}
SOFT_EXITS = ("ease", "filter_out", "fade", "freeze_wash", "filter_echo")
FRESH = 1.0             # credit for a real move not heard in the last eight handovers
SOFT_TWICE = 2.5        # score off a soft handover right after another one
SHOWPIECES = ("lyric_loop", "roll_drop", "bend", "vocal_over_loop", "loop_roll", "mashup", "trade", "bass_swap",
              "drums_in", "acapella_drop", "filter_swap",
              "drop_swap", "vocal_throw", "reverse_in", "stutter_in", "gate_chop", "scratch_out", "double_drop", "juggle", "ride")
EXIT_STOP_DB = -26.0     # A's exit bar has a stop in it (quietest half beat, no voice): no soft exit
DIP_DB = 4.0            # A's exit bar this much below the bar before it: no soft exit there
MATCH_JUMP = 1.5         # A's chorus straight into B's chorus or drop, on a pair that fits
SHOW_DUE = 1.5           # a showpiece after two soft handovers in a row
LAST_RESORT = ("cut", "echo_cut")
ROLLS = ("roll_drop", "loop_roll")
# Moves that loop A's last bar (or the beats before it): that bar must be a steady groove.
ROLL_LOOP_FADE = (0.1, 0.35)   # a roll's first pass rises from 35% over 0.1 s under A's ringing tail
ROLL_FADE_IN = 0.0   # Blind roll test, 2026-12-18: off won twice, one tie.


def _root_hz(ta) -> float:
    from .remix import _root_hz as root
    return root(ta)


LOOP_SRC = ("loop_roll", "roll_drop", "lyric_loop", "bend", "vocal_over_loop")
BASS_SWAP_MAX_S = 48.0   # longest a phrase-long bass swap may run
PICKUP_BEATS = 1.5       # B's first word may start this long before the bar it lands on
GLUED_S = 15.0           # nobody sings a line this long: the voice detector missed the breaths
TRICKS = ("scratch_out", "gate_chop", "stutter_in", "reverse_in")
LOSE_PICKUP = ("roll_drop", "acapella_drop")     # moves that open B's voice only on the one
BACKUPS = 3              # other moves kept for a plan the judge may turn down...
BACKUP_GAP = 10.0        # ...none scoring further than this below it
LAND_FLOOR_DB = -32.0    # B never lands on a bar whose quietest half beat (no voice) is below this
DEBUG_CANDS: list | None = None   # set to a list to collect every pair's ranked candidates
EASE_CREEP = True        # ease: B's last two lead-in beats creep in quietly under A     # only when no other move can be planned for the pair
GENRE_OF: dict[str, str] = {}         # song path -> its genre tag, set for each plan
HOLE_DB = -30.0         # a bar whose quietest half beat (no voice) is below this has a stop in it...
HOLE_REL = 10.0          # ...as long as that is this far under the song's usual bar (sparse beats are full of gaps)
HOLE_COST = 10.0         # score off a move that leans on such a bar while the other song is not there to fill it
VOX_WAIT_MAX = 2.5                    # longest B's voice may stay held back after B comes in (s)
# Club tricks a soft song (a ballad, a chill track) should not get when anything smoother works.
HARD_MOVES = ("roll_drop", "trade", "lyric_loop", "loop_roll", "echo_cut", "cut", "acapella_drop",
              "drop_swap", "stutter_in", "gate_chop", "scratch_out", "juggle")
HARMONIC_W = 5.0         # running order: points per unit of djprior.harmonic_cost (probe: 1 -> 3 -> 6 took clashes 44% -> 34% -> 33%)
LEARNED_W = 2.0          # running order: points per log-odds of "a real DJ plays this next"
GENRE_STEP = 12.0        # running-order cost of one genre change (keeps genres together in blocks)
PHRASE_BARS = 4           # the shortest beatmix: one phrase
PHRASE_MAX_S = 14.0       # ...as long as a phrase fits in this (very slow songs keep 2 bars)
BANG_DB = 4.0            # a bar this much louder than the two before it is a "bang": the song's first big hit


def _low_end_entry(a, b, a0: int, b0: int, length: int, ratio: float) -> int | None:
    """Find a sustained incoming low-end rise within a validated, synchronized blend.

    Cached bass is track-relative kick plus bass energy, not an isolated bassline.
    Keep the swap away from the fades and require A to carry the preceding bar too.
    """
    aa, bb = a.bar_bass_db, b.bar_bass_db
    if ratio <= 0 or length < 4:
        return None
    found = []
    first = max(b0 + 1, 2, math.ceil(b0 + 0.25 * length / ratio))
    last = min(len(bb) - 2, math.floor(b0 + 0.75 * length / ratio),
               math.floor(b0 + length / ratio) - 2)
    for j in range(first, last + 1):
        offset = (j - b0) * ratio
        ai = int(math.floor(a0 + offset))
        outgoing = aa[max(a0, ai - 1):ai + 1]
        recent, incoming = bb[j - 2:j], bb[j:j + 2]
        if (len(outgoing) != 2 or not all(math.isfinite(x) for x in outgoing)
                or not all(math.isfinite(x) for x in recent)
                or not all(math.isfinite(x) for x in incoming)):
            continue
        incoming_floor = min(incoming)
        # Compare with both preceding bars so an established low end cannot register a bar late.
        rise = incoming_floor - max(recent)
        if incoming_floor >= -8.0 and rise >= 4.0 and min(outgoing) >= -10.0:
            found.append((abs(offset - length / 2), -rise, j))
    return min(found)[2] if found else None


def bang(t, d: int) -> float:
    """How hard bar d hits compared with the two bars before it, dB (0 when it is not loud).
    A song opened on its bang must land that hit on the transition's downbeat at full level."""
    e, b = t.bar_energy_db, t.bar_bass_db
    if d >= len(e) or e[d] < -5.0:
        return 0.0
    if d == 0:
        return 6.0           # a song that starts loud from its first bar
    pe = float(np.mean(e[max(0, d - 2):d]))
    pb = float(np.mean(b[max(0, d - 2):d]))
    return max(0.0, e[d] - pe, 0.7 * (b[d] - pb))


def _power_lift(track, bar: int) -> float:
    """Reward an arrival that stays strong through the following bar."""
    energy, bass = track.bar_energy_db, track.bar_bass_db
    if bar < 2 or bar + 1 >= min(len(energy), len(bass)):
        return 0.0
    entry, lows = min(energy[bar:bar + 2]), min(bass[bar:bar + 2])
    lift = min(entry - max(energy[bar - 2:bar]), lows - max(bass[bar - 2:bar]))
    if not math.isfinite(lift) or entry < -8.0 or lows < -10.0 or lift < 3.0:
        return 0.0
    return min(1.0, lift / 8.0)
SYNCED = ("blend", "mashup", "filter_swap", "loop_roll", "vocal_over_loop", "lyric_loop", "scratch_in",
          "drums_in", "trade", "drum_bridge", "bass_swap",
          "ride", "double_drop", "juggle")  # on a shared beat
BLENDS = ("blend", "mashup", "filter_swap", "drums_in", "trade", "drum_bridge", "bass_swap",
          "ride", "double_drop", "juggle")   # B starts under A, drop on A's exit bar
LOW_EQ_SWAPS = ("blend", "bass_swap", "filter_swap", "ride")
# Smooth in, smooth out (listening, 2026-12-08: "pretty direct, rough; heavy, but with some smoothness").
# B still lands at full level on the one; what changes is the way in and the way out:
#   swell  beats of B's own lead-in that rise under the trick (only where the trick already runs
#          at B's tempo, so the two never flam), bass held back to the one
#   riser  a noise sweep building into the drop, for tricks that run at A's tempo (no beat clash)
#   tail   A's last loop rings on as a short high-passed reverb under B's first beats
SMOOTH = {"chill": {"swell": 4, "tail": 0.5, "riser": 0.0},
          "normal": {"swell": 2, "tail": 0.35, "riser": 0.07},
          "hype": {"swell": 2, "tail": 0.35, "riser": 0.08}}
RISER_EVERY = 2          # at most one riser in this many transitions: a build, not a habit


# --------------------------------------------------------------------------- tempo junctions

def junction(a, b) -> dict:
    """Shared tempo for the A to B transition. ra/rb: playback rates of A and B there."""
    r, _ = tempo_relation(a, b)
    # A bends to B's tempo on its way out. A pair further apart than A alone may go (MAX_HOLD)
    # meets in the middle, the way DJs pitch both records (91% of the mined handovers sit within
    # 4%): A moves half the gap, B starts half the gap off its own tempo and drifts home slowly
    # (B_DRIFT_S) once A is gone. Ozan OK'd B moving, 2026-12-13 (a fast solo glide sounded
    # strange on 2026-12-08, so the drift is slow).
    T = b.bpm * r
    gap = T / a.bpm
    ra, rb = gap, 1.0
    locked = abs(ra - 1) <= MAX_HOLD
    if not locked and abs(gap - 1) <= SPLIT_MAX:
        ra = math.sqrt(gap)
        rb = 1.0 / ra
        locked = True
    if not locked:
        ra = rb = 1.0
    return {"r": r, "ra": ra, "rb": rb, "locked": locked}


HOME_S = 8.0    # seconds the outgoing song takes to glide to the next song's tempo
RIDE_GLIDE_S = 22.0      # longest glide, for a tempo ride
SPLIT_MAX = 0.08         # a gap up to this is split between A and B (each moves about half)
B_DRIFT_S = 30.0         # B drifts back to its own tempo this slowly after a split
RIDE_MAX = 0.09          # tempo ride: most A rides its tempo toward B's for a real blend


def tempo_map(ta, rate_in: float, rate_out: float, ramp0: float, ramp1: float,
              anchor_track: float, anchor_global: float) -> list[tuple[float, float]]:
    """Anchors (track time, global time) for a whole track: rate_in until ramp0, a slow
    steady drift to rate_out by ramp1, rate_out after. Anchored so anchor_track plays at
    anchor_global. The drift is linear: the speed never jumps, and no stretch of it changes
    faster than the average (an S-curve would be half again as fast in its middle)."""
    pts = np.unique(np.concatenate([[0.0], np.asarray(ta.beats, float), [ta.duration]]))
    pts = pts[(pts >= 0) & (pts <= ta.duration)]
    mid = 0.5 * (pts[1:] + pts[:-1])
    # A tempo ride (more than MAX_HOLD away) glides slower, the way a DJ rides the pitch fader
    # over a few phrases: 8 s per 4%, at most RIDE_GLIDE_S.
    home_up = B_DRIFT_S if abs(rate_in - 1) > 1e-6 else HOME_S      # B drifting home after a split
    home_dn = min(RIDE_GLIDE_S, HOME_S * max(1.0, abs(rate_out - 1) / MAX_HOLD))
    if ramp1 - ramp0 > home_up + home_dn and (abs(rate_in - 1) > 1e-6 or abs(rate_out - 1) > 1e-6):
        # Back to the song's own tempo soon after it lands, untouched through the middle (no
        # time-stretch there: cleaner, and most of the render time saved), and away from it
        # again only on the way into the next mix.
        up = np.clip((mid - ramp0) / home_up, 0.0, 1.0)
        down = np.clip((ramp1 - mid) / home_dn, 0.0, 1.0)
        rate = np.where(mid < ramp0 + home_up, rate_in + (1.0 - rate_in) * up,
                        np.where(mid > ramp1 - home_dn, rate_out + (1.0 - rate_out) * down, 1.0))
    elif ramp1 > ramp0:
        w = np.clip((mid - ramp0) / (ramp1 - ramp0), 0.0, 1.0)
        rate = rate_in + (rate_out - rate_in) * w
    else:
        rate = rate_in + (rate_out - rate_in) * (mid >= ramp0).astype(float)
    g = np.concatenate([[0.0], np.cumsum(np.diff(pts) / rate)])
    shift = anchor_global - float(np.interp(anchor_track, pts, g))
    return [(float(t), float(x + shift)) for t, x in zip(pts, g)]


# --------------------------------------------------------------------------- planning

def _bar_time(t, bar: float) -> float:
    """Track time at a fractional bar position."""
    db = np.asarray(t.downbeats, float)
    return float(np.interp(bar, np.arange(len(db)), db))


def _regular(t, b0: int, b1: int, tol: float = 0.02) -> bool:
    """True if bars b0..b1 have the normal bar length (the beat grid did not slip there)."""
    db = np.asarray(t.downbeats, float)
    if b0 < 0 or b1 >= len(db) or b1 <= b0:
        return False
    ref = float(np.median(np.diff(db[max(0, b0 - 8):min(len(db), b1 + 9)])))
    return abs((db[b1] - db[b0]) / ((b1 - b0) * ref) - 1) <= tol


def body_end(ta, vm) -> int:
    """Bar where the song's body ends and its outro begins: after the last loud section and the
    last sung line, whichever is later. A DJ plays everything up to here and skips the rest."""
    n = ta.n_bars
    loud = [sg.end_bar for sg in getattr(ta, "sections", []) if sg.level != "low"]
    end = max(loud) if loud else n
    if vm is not None and vm.lines:
        t_last = max(ln.end for ln in vm.lines)
        bar = int(np.searchsorted(ta.downbeats, t_last))
        end = max(end, bar)
    return int(min(n - 1, max(8, end)))


def plan_move(a: TrackContext, b: TrackContext, history: list[TransitionPlan], J: dict,
              mood=None, a_from: int = 0, switch: tuple[str, str] | None = None,
              last_look: bool = False, want: str | None = None) -> TransitionPlan | None:
    """Best move from A into B. a_from is the bar where A landed, so A plays long enough.
    switch: (A's genre, B's genre) when the set changes genre here (rap into pop-folk, say).
    last_look: nothing clean was found, so A's voice may also stop at a breath inside a verse:
    a real move there beats a plain fade that cuts it anywhere.
    want: only this technique (a backup for a plan the judge turned down)."""
    from .mood import MOODS, blend_shape, fit_bars, style
    from .vocals import phrase_end_in

    mood = mood or MOODS["normal"]
    BASE = mood.base

    ta, tb, vmA, vmB = a.ta, b.ta, a.vm, b.vm
    if vmA is None or vmB is None or ta.n_bars < 16 or tb.n_bars < 8:
        return None
    from .levels import audible_span, inst_bars, inst_floor, quiet
    la, lb = inst_bars(ta), inst_bars(tb)     # each bar's level without its voice
    fa = inst_floor(ta)                       # ...and of its quietest half beat (beat stops)
    fb = inst_floor(tb)
    a_heard_to = audible_span(ta)[1]          # A's music really stops here (silence or fade after)
    nA, nB = ta.n_bars, tb.n_bars
    beatA, beatB = 60.0 / ta.bpm, 60.0 / tb.bpm
    r, ra, rb, locked = J["r"], J["ra"], J["rb"], J["locked"]
    hold = max(abs(ra - 1), abs(rb - 1))
    kd = camelot_distance(ta.camelot, tb.camelot)
    from . import structure as _st
    from .compat import adjust as fit_adjust, match as fit_match
    st_a, st_b = _st.analyse(a), _st.analyse(b)
    fit = fit_match(ta, tb, GENRE_OF.get(ta.path, ""), GENRE_OF.get(tb.path, ""))
    if not locked and fit.grade != "poor":
        # On paper the pair fits (often half or double time), but the engine will not hold the two
        # tempos together here, so each beat runs on its own: nothing may loop or layer over that
        # (v14: a lyric loop from 68 into 128 BPM flammed by 310 ms).
        fit.grade = "poor"
    a_bounds = structure_bars(a)
    hooks_b = {e for e, lab in b.entries if lab == "hook"}
    hook_starts_a = {h0 for h in a.hooks for h0 in (h.start_bar, *h.repeats)}
    b_bounds = structure_bars(b) | hooks_b
    # Like a DJ: A hands over when its verse or hook is done, and B's voice starts a verse or
    # hook, never somewhere in the middle of one.
    endsA, _ = verse_marks(vmA, ta, sorted(a_bounds))
    startsB = entry_marks(vmB, tb, sorted(b_bounds))
    # A song whose beat grid wanders is never beatmatched: it leaves on an echo or a fade.
    sa, sb = style(ta, vmA), style(tb, vmB)
    loose = "loose" in (sa, sb)
    blend_bars, blend_max_s = blend_shape(mood, sa, sb)
    # Length by genre, the way DJs of each scene mix: club music rides long phrase blends; rap,
    # pop folk and pop change quickly and keep the energy up.
    from .genre import FAMILY, _canon
    fam_a = FAMILY.get(_canon(GENRE_OF.get(ta.path, "")))
    fam_b = FAMILY.get(_canon(GENRE_OF.get(tb.path, "")))
    if fam_a == fam_b == "club":
        blend_bars, blend_max_s = max(blend_bars, 2 * mood.blend_bars), max(blend_max_s, 2 * mood.blend_max_s)
    elif fam_a in ("rap", "folk", "pop") and fam_b in ("rap", "folk", "pop"):
        blend_max_s *= 0.9
    elif "chill" in (fam_a, fam_b):
        blend_max_s *= 1.3
    if mood.max_play_s > 0:
        # Full vibe mix: a song has half a minute, so a blend may take only a short slice of it
        # (Ozan, 2026-12-18: "the blend is good but it takes too much of the songs").
        blend_max_s = min(blend_max_s, VIBE_BLEND_S)
    used = [p.technique for p in history]
    prev = history[-1] if history else None

    def variety(tech: str) -> float:
        # Ozan, 2026-12-12: "the more transition variety the better, not just 2-3 moves". A move
        # costs more the more it ran in the last eight handovers, and a real move the set has not
        # heard for that long gets a little credit.
        recent = used[-8:]
        n = recent.count(tech)
        pen = -(3.0 if tech == "echo_out" else 2.5) * n - (1.5 if n >= 2 else 0.0)
        if n == 0 and len(used) >= 2 and tech not in LAST_RESORT + SOFT_EXITS:
            pen += FRESH
        for fam in (LOOPS, HANDS):
            if tech in fam:
                pen -= mood.loop_ration * sum(u in fam for u in recent)
        if prev is not None and prev.technique == tech:
            pen -= mood.repeat_pen
        if tech in ROLLS:
            pen -= mood.roll_ration * sum(u in ROLLS for u in recent)
        if tech in SOFT_EXITS:
            pen -= 1.5 * sum(u in SOFT_EXITS for u in recent)   # smooth exits share one ration
        from .djmoves import GIMMICK_EVERY, GIMMICKS
        if tech in GIMMICKS and any(u in GIMMICKS for u in used[-(GIMMICK_EVERY - 1):]):
            pen -= 9.0                                          # real DJs: effects are 0.2% of handovers
        return pen

    def base_drop_bonus(d: int, label: str) -> tuple[float, str]:
        loud = d < len(tb.bar_energy_db) and tb.bar_energy_db[d] >= -6.0
        hit = bang(tb, d) >= BANG_DB
        extra, why_hit = (1.5, ", its first big hit right on the one") if hit else (0.0, "")
        if label == "hook":
            return 4.0 + mood.hook_bonus + extra, f"B's hook lands as A leaves (B bar {d}){why_hit}"
        if label == "verse":
            return 2.0 + (0.5 if loud else 0.0) + extra, f"B's full section lands as A leaves (B bar {d}){why_hit}"
        return (1.0 if loud else -2.0) + extra, f"B lands at bar {d}{why_hit}"

    @cache
    def drop_bonus(d: int, label: str) -> tuple[float, str]:
        sc0, why0 = base_drop_bonus(d, label)
        if d in best_occ:
            sc0, why0 = sc0 + VIBE_BEST_BONUS, why0 + ", on its best hook"
        q, qwhy = _st.entry_quality(st_b, d, mood.name)
        if d in early:
            q, qwhy = max(q, 0.0), "the hook's first line starts right there"
        lift = _power_lift(tb, d) if not st_b.fading[min(d, nB - 1)] else 0.0
        energy_why = ", with a sustained lift in level and bass" if lift else ""
        return sc0 + q + lift, why0 + energy_why + (f"; {qwhy}" if qwhy else "")

    drops: dict[int, str] = {}
    # Full vibe mix: B plays only half a minute, so it may land on any of its hooks, not just one
    # near the top, and never on its intro when a hook can take the landing.
    vibe = mood.max_play_s > 0
    reach_hook, reach_entry = (0.8, 0.8) if vibe else (0.35, 0.3)
    # Where B's body starts (after its intro) and the starts of its first choruses or drops.
    if 0 < st_b.body_start <= nB * reach_hook and st_b.body_start + 1 < len(tb.downbeats):
        drops[st_b.body_start] = "hook" if st_b.label(st_b.body_start) in ("chorus", "drop") else "verse"
    for e in range(1, int(nB * reach_hook)):
        if st_b.starts_section(e) and st_b.label(e) in ("chorus", "drop") and e + 1 < len(tb.downbeats):
            drops.setdefault(e, "hook")
    for e, lab in b.entries:
        if e <= nB * reach_entry and e + 1 < len(tb.downbeats):   # skip the intro, not half the song
            drops.setdefault(e, lab)
    # Full vibe mix: every start of B's best hook (its highest scoring repeated part) is a landing
    # spot, so the half minute B gets is its best half minute. drop_bonus favours them strongly.
    best_occ: set[int] = set()
    if vibe and b.hooks:
        top = vibe_best_hook(b.hooks)
        best_occ = {o for o in (top.start_bar, *top.repeats) if 0 < o < nB - 1 and o + 1 < len(tb.downbeats)}
        for o in best_occ:
            drops[o] = "hook"
    if not (vibe and any(lab == "hook" for lab in drops.values())):
        for e in (0, 4, 8):
            if e < len(tb.bar_energy_db) and tb.bar_energy_db[e] >= -6.0:
                drops.setdefault(e, "intro")
                break
    # Never land B on a near-silent bar (a song that opens with a breath or a crackle): whatever
    # the move, the room would hear nothing at the handover.
    drops = {e: lab for e, lab in drops.items() if not (st_b.label(e) == "outro" or st_b.fading[min(e, nB - 1)])} or drops
    loud_drops = {e: lab for e, lab in drops.items()
                  if e < len(tb.bar_energy_db) and tb.bar_energy_db[e] >= -12.0}
    if loud_drops:
        drops = loud_drops
    all_drops = dict(drops)
    early: set[int] = set()                   # bars where a hook's first line starts before the hook's own bar
    # Nor on a bar that is loud only with B's voice when that voice must wait for A's to end:
    # B's beat alone would land thin (a rap over a soft beat, v8g: -20 dB).
    beat_drops = {e: lab for e, lab in drops.items()
                  if not (quiet(lb, [e], -10.0) and e < len(vmB.bar_activity) and vmB.bar_activity[e] > 0.6)}
    if beat_drops:
        drops = beat_drops
    # Nor in the middle of B's line: a rapper half way through a bar of words is the middle of a
    # verse to the room ("transitioned right into the middle of verse", 2026-12-18; 54% of
    # landings had a line running across the bar). Lines that start at the bar are fine.
    def _mid_line(e: int, pick: float = 0.25) -> bool:
        td = float(tb.downbeats[min(e, len(tb.downbeats) - 1)])
        return any(ln.start < td - pick and ln.end > td + 0.25 for ln in vmB.lines)

    # B's strong entries: its hooks, choruses, drops and the start of its body. The line test above
    # threw them out and left the intro (Ozan, 2026-12-31, Peperudka into Prahosmukachka): one for a
    # word sung 0.27 s before the bar, one because the voice detector glued 50 s of singing into a
    # single "line". So a pickup counts as a start (its word is played), a glued line does not count
    # against a bar that both the hook finder and the structure call a start, and a hook whose line
    # begins a bar or two early lands there.
    strong = {e for e, lab in all_drops.items() if lab == "hook" or e == st_b.body_start and lab != "intro"}
    b_hook_at = {o for h in b.hooks for o in (h.start_bar, *h.repeats)}

    def _glued(e: int) -> bool:
        td = float(tb.downbeats[min(e, len(tb.downbeats) - 1)])
        return (e in b_hook_at and st_b.starts_section(e) and st_b.label(e) in ("chorus", "drop")
                and any(ln.start < td - 0.25 and ln.end > td + 0.25 and ln.end - ln.start > GLUED_S for ln in vmB.lines))

    glued = {e for e in strong if _mid_line(e, PICKUP_BEATS * beatB) and _glued(e)}
    opens = {e for e in strong if not _mid_line(e, PICKUP_BEATS * beatB)} | glued
    for o in sorted(strong - opens - best_occ):
        e = next((e for e in (o - 1, o - 2) if e > 0 and not _mid_line(e) and not (fb is not None and e < len(fb)
                  and fb[e] < LAND_FLOOR_DB) and tb.bar_energy_db[e] >= -8.0), None)
        if e is not None:
            drops[e] = "hook"
            opens.add(e)
            early.add(e)
    if early:
        startsB = np.unique(np.concatenate([startsB, [ln.start for ln in vmB.lines for e in early
                                                      if abs(ln.start - float(tb.downbeats[e])) <= 0.25 * beatB]]))

    # A best hook usually starts with a pickup sung across its bar line, so its own bar is
    # mid-line. Land where that line begins instead, a bar or two early, and the hook comes in whole.
    for o in sorted(best_occ):
        if _mid_line(o):
            for e in (o - 1, o - 2):
                if e > 0 and not _mid_line(e):
                    drops[e] = "hook"
                    best_occ.add(e)
                    break
    clean = {e: lab for e, lab in drops.items() if e in opens or not _mid_line(e)}
    if clean:
        drops = clean
    # Nor on a bar with a hole in it: one hit, then half a beat of silence before the song gets
    # going (Tip Toe into a cold-open intro, v14: 48 dB of dead air right after the one).

    def holed(fl, b0: int, b1: int) -> bool:
        return fl is not None and _holed(fl, b0, b1)

    if fb is not None:
        solid = {e: lab for e, lab in drops.items() if not (e < len(fb) and fb[e] < LAND_FLOOR_DB)}
        if solid:
            drops = solid
    # A pair that does not fit gets a clean handover with no overlap, so the bar B lands on is all the
    # room hears: never a dull intro when B has a strong entry anywhere in its first 60%.
    if fit.grade == "poor" and mood.name != "chill":
        def dull(e: int) -> bool:
            return e not in b_hook_at and e not in opens and st_b.label(e) == "intro"

        if all(dull(e) for e in drops):
            for e in range(1, min(int(0.6 * nB), len(tb.downbeats) - 1)):
                if (st_b.starts_section(e) or e in b_hook_at) and st_b.label(e) not in ("intro", "outro", "breakdown") \
                        and tb.bar_energy_db[e] >= -6.0 and not st_b.fading[e] and not _mid_line(e, PICKUP_BEATS * beatB) \
                        and not (fb is not None and e < len(fb) and fb[e] < LAND_FLOOR_DB):
                    drops[e] = "hook" if e in b_hook_at or st_b.label(e) in ("chorus", "drop") else "verse"
        if not all(dull(e) for e in drops):
            drops = {e: lab for e, lab in drops.items() if not dull(e)}
    glued &= set(drops)
    if glued:
        startsB = np.unique(np.concatenate([startsB, [float(tb.downbeats[e]) - 0.03 for e in glued]]))

    cands: list[TransitionPlan] = []
    # One vibe: a soft song (ballad, chill) next to a loud one is no pair for a long overlap
    # (Ozan, 2026-12-13: bass swaps "not matching the moods", a double drop "just not a good pair").
    from .mood import soft as _soft
    vibe_ok = bool(_soft(ta, vmA, GENRE_OF.get(ta.path, ""))) == bool(_soft(tb, vmB, GENRE_OF.get(tb.path, "")))
    # Tempo ride (djmoves): a pair a little too far apart to hold (MAX_HOLD) but within RIDE_MAX:
    # A rides its tempo over to B's on its way out, and the two get a real blend.
    from . import newmoves, tastemodel
    tm = tastemodel.on()
    nm = newmoves.on() and newmoves.keys_fit(fit)      # the new mixing rules, unless switched off
    nm_soft = nm and (not vibe_ok or bool(_soft(ta, vmA, GENRE_OF.get(ta.path, ""))))
    ride_ra = None
    if (not locked and not loose and fit.key_rel in ("same", "relative", "adjacent", "boost") and abs(r - 1.0) < 1e-6
            and BASE.get("ride", OFF_SCORE) > OFF_SCORE):
        _x = tb.bpm * r / ta.bpm
        if MAX_HOLD < abs(_x - 1) <= RIDE_MAX:
            ride_ra = _x
    n_fade = fit_bars(mood.fade_s, 240.0 / max(60.0, ta.bpm), most=max(1, mood.fade_bars))
    tempo_why = (f"both held at {ta.bpm * ra:.1f} BPM for the mix (A {100 * (ra - 1):+.1f}%, "
                 f"B {100 * (rb - 1):+.1f}%), each drifts back slowly while it plays alone"
                 if locked else f"tempos too far apart to lock ({ta.bpm:.0f} vs {tb.bpm:.0f} BPM): each keeps its own")
    a_land = float(ta.downbeats[min(a_from, len(ta.downbeats) - 1)])
    # Play the whole body of the song: aim the exit at the bar where the outro starts.
    body = body_end(ta, vmA)
    # Never aim into A's fade-out: the target is at most the bar where its fade begins.
    fade_at = None                              # start of the fade-out run that ends the song
    k = min(len(st_a.fading), st_a.music_end + 1) - 1
    while k >= int(0.6 * nA) and st_a.fading[k]:
        fade_at, k = k, k - 1
    if fade_at is not None and fade_at > a_from + 8:
        body = min(body, fade_at)
    target = a_from + mood.exit_target * (body - a_from)
    first = max(8, a_from + int((body - a_from) * mood.play_from))
    # Shorter plays (v14): a DJ rides a song's best part and moves on. A may leave once its
    # biggest hook has played (never before), and aims for the end of the mood's number of
    # choruses from there; chill still plays the song out.
    if mood.hooks_before_exit < 99:
        ch_ends = [c for c in range(a_from + 4, nA)
                   if st_a.ends_section(c) and st_a.label(c - 1) in ("chorus", "drop")]
        best_hook = max(a.hooks or [], key=lambda h: h.score, default=None)
        hook_done = None
        if best_hook is not None:
            occ = sorted(o for o in (best_hook.start_bar, *best_hook.repeats) if o >= a_from - 2)
            if occ:
                hook_done = occ[0] + (best_hook.end_bar - best_hook.start_bar)
        if hook_done is None and ch_ends:
            hook_done = ch_ends[0]
        if hook_done is not None and a_from + 8 <= hook_done < body:
            after = [c for c in ch_ends if c >= hook_done - 1]
            aim = after[min(mood.hooks_before_exit, len(after)) - 1] if after else hook_done
            target = min(target, max(hook_done, aim))
            first = max(8, min(first, hook_done))
    # A short song (under two minutes) cannot give the mood's full minimum: play 70% of its body.
    min_play = min(mood.min_play_s, 0.7 * max(0.0, float(ta.downbeats[min(body, nA - 1)]) - a_land))
    while first < nA - 1 and float(ta.downbeats[first]) - a_land < min_play:
        first += 1
    if mood.max_play_s > 0:
        # Full vibe mix: A leaves between min_play_s and max_play_s after it lands, aiming at
        # 80% of the cap, wherever that falls in the song.
        # The relaxed retries never go under VIBE_MIN_S: a song that is gone in 8 seconds is a
        # skip, not a mix.
        first = int(np.searchsorted(ta.downbeats, a_land + max(mood.min_play_s, VIBE_MIN_S) - 0.05))
        first = int(np.clip(first, a_from + 2, max(a_from + 2, nA - 2)))
        # Aim early enough that a loop or roll after the exit bar still ends inside the window.
        target = float(np.searchsorted(ta.downbeats, a_land + 0.7 * mood.max_play_s))
        # Half a minute of a song with a voice in every bar has few bars where nobody sings, and
        # they are rarely where a phrase of the beat ends: a third of the handovers left in the
        # middle of one (2026-12-29). A breath on the phrase line competes with them from the start.
        last_look = True
    # Up to the song's own last bar line: a song whose voice runs to the end can still hand over
    # there, with B landing on the one as A finishes.
    for s in range(first, min(nA, len(ta.downbeats) - 1) + (1 if len(ta.downbeats) > nA else 0)):
        if float(ta.downbeats[s]) > a_heard_to - 0.1:
            break                                   # past the end of A's music
        if mood.max_play_s > 0 and float(ta.downbeats[s]) - a_land > mood.max_play_s:
            break                                   # full vibe mix: past A's time

        exit_sc = ((2.0 if s in a_bounds else 0.0 if s % 4 == 0 else -0.5)
                   # leaving early cuts the song short (worse); leaving late eats into the outro
                   - mood.exit_slope * (1.5 * max(0.0, target - s) + max(0.0, s - target)))
        exit_why = (f"A leaves on {'its section line' if s in a_bounds else 'a 4-bar line' if s % 4 == 0 else 'the end of a line'}"
                    f" at bar {s}")
        xq, xwhy = _st.exit_quality(st_a, s)
        exit_sc += xq
        if mood.max_play_s > 0 and not st_a.on_phrase(s, 4):
            exit_sc -= VIBE_OFF_PHRASE
        if xwhy:
            exit_why += f" ({xwhy})"

        # ---- blend and mashup: A from bar s - L to s, B lands on drop d at bar s.
        # Length by mood and style (long for club tracks, short for vocal-led songs), halved
        # on slow songs so a blend stays inside the mood's time budget.
        bar_g = _bar_len(ta, s - 1) / ra
        L0 = max(2, fit_bars(blend_max_s, bar_g, most=blend_bars))
        # A beatmix runs at least one musical phrase (Rock The Dancefloor, Step Three: "a phrase
        # being the minimum length"): a 2-bar overlap on slow songs was over before it was heard.
        if L0 < PHRASE_BARS and PHRASE_BARS * bar_g <= (VIBE_PHRASE_S if mood.max_play_s > 0 else PHRASE_MAX_S):
            L0 = PHRASE_BARS
        # A phrase-long bass swap (16 bars, or 8 on slow songs) for pairs that really fit, the way
        # house, afro and long pop blends run; every other blend keeps the mood's length.
        lengths = [(L0, ("blend", "mashup", "filter_swap", "drums_in", "trade", "drum_bridge")
                    + (("bass_swap",) if L0 >= 8 else ()))]
        # A pair held back only by its keys (tempos lock): a short EQ swap, as DJs do (compat.SHORT_EQ).
        from .compat import SHORT_EQ, SHORT_EQ_BARS, TEMPO_PERFECT as _TP
        if fit.grade == "poor" and fit.tempo_gap <= _TP and fit.tempo_k == 1.0 and L0 > SHORT_EQ_BARS:
            lengths.append((SHORT_EQ_BARS, SHORT_EQ))
        if fit.grade == "perfect" and BASE.get("bass_swap", OFF_SCORE) > OFF_SCORE:
            for Lx in (16, 8):
                if Lx > L0 and Lx * _bar_len(ta, s - 1) / ra <= (VIBE_BLEND_S if mood.max_play_s > 0 else BASS_SWAP_MAX_S):
                    lengths.append((Lx, ("bass_swap",)))
                    break
        n_old = len(lengths)
        if nm and locked:
            lengths += newmoves.lengths(lengths, fit, fam_a, fam_b, nm_soft, bar_g,
                                        VIBE_BLEND_S if mood.max_play_s > 0 else newmoves.PHRASE_S)
        for i_len, (L, techs) in enumerate(lengths):
            if not locked:
                if ride_ra is None or (L, techs) != lengths[0]:
                    continue
                techs = ("ride",)
                # Ride into what real DJs do most (40% of the mined handovers, about 18 s): a
                # phrase-long bass swap, 8 bars where they fit the mood's time.
                if L < 8 and 8 * _bar_len(ta, s - 1) <= (blend_max_s if mood.max_play_s > 0 else max(blend_max_s, 18.0)):
                    L = 8
            if not loose and s - L >= nA * min(0.4, mood.play_from - 0.05):
                a0 = s - L
                nb = int(round(L / r))
                for d, lab in list(drops.items()) + [(nb, "intro")]:
                    b0 = d - nb
                    if b0 < 0 or d + 1 >= len(tb.downbeats):
                        continue
                    if not (_regular(ta, a0, s) and _regular(tb, b0, d)):
                        continue
                    if i_len >= n_old and L >= newmoves.PHRASE and not newmoves.rides(ta, tb, a0, b0, L):
                        continue
                    dsc, dwhy = drop_bonus(d, lab)
                    tA0 = float(ta.downbeats[a0])

                    def a_to_b(t_a: float) -> float:
                        pos = np.interp(t_a, ta.downbeats, np.arange(len(ta.downbeats)))
                        return _bar_time(tb, b0 + (pos - a0) / r)

                    ae = np.asarray(ta.bar_energy_db[a0:s])
                    bi = np.clip(b0 + (np.arange(L) / r).astype(int), 0, len(tb.bar_energy_db) - 1)
                    be = np.asarray(tb.bar_energy_db)[bi]
                    dead = 0.6 * float(np.sum(np.maximum(0.0, -8.0 - 10 * np.log10(10 ** (ae / 10) + 10 ** (be / 10)))))
                    act_a = float(np.mean(vmA.bar_activity[a0:s]))
                    # B's voice is held back until A's is done: if B's lead-in is mostly voice, what
                    # is left of B under A is thin and the handover sags.
                    act_b = float(np.mean(vmB.bar_activity[max(0, b0):d])) if d > b0 else 0.0
                    low_entry = _low_end_entry(ta, tb, a0, b0, L, r)
                    for tech in techs:
                        if BASE.get(tech, OFF_SCORE) <= OFF_SCORE:
                            continue
                        if tech == "trade" and not (fit.grade == "perfect" and st_a.on_phrase(a0, 4)
                                                    and st_b.on_phrase(b0, 4)):
                            continue        # back and forth only when beat, tempo, key and phrases all line up
                        if tech in ("drums_in", "trade", "drum_bridge"):
                            if not _new_move_ok(tech, ta, tb, vmA, vmB, a0, s, b0, d, L, kd, lb):
                                continue
                        lo, hi = {"mashup": (0.45, 0.92), "drums_in": (0.3, 0.7), "trade": (0.0, 1.0),
                                  "drum_bridge": (0.0, 0.45)}.get(tech, (0.0, 0.6))
                        w0, w1 = _bar_time(ta, a0 + lo * L), _bar_time(ta, a0 + hi * L)
                        ok, pe = _a_rest(vmA, endsA, w0, w1)
                        if tech == "trade":
                            ok, pe = True, None            # the voices take turns on purpose
                        breath = False
                        if last_look and not ok and tech in ("blend", "bass_swap", "filter_swap"):
                            # A sings on while B comes in under it, and stops at a breath.
                            pe = _breath(a, _bar_time(ta, a0 + 0.3 * L), float(ta.downbeats[s]) - 0.25 * beatA)
                            ok = breath = pe is not None
                        if not ok or (tech == "mashup" and (pe is None or pe < w0 or act_a < 0.5)):
                            continue
                        # A mashup takes A's beat out a third of the way in: B must already be playing
                        # loud from there, or A's rapper is left over a soft intro (v8d: -19 dB).
                        if tech == "mashup" and float(np.min(be[int(0.3 * L):])) < -8.0:
                            continue
                        # B's voice waits for A's rapper, so a voice-led B lead-in is silent under it.
                        if tech == "mashup" and act_b > 0.4:
                            continue
                        if tech == "mashup" and quiet(lb, range(b0 + int(0.3 * (d - b0)), d), -10.0):
                            continue
                        t_free = a_to_b(pe) + 0.1 if pe is not None else float(tb.downbeats[b0])
                        von = _b_verse_on(vmB, startsB, max(t_free, float(tb.downbeats[b0]) - 1.5 * beatB),
                                          float(tb.downbeats[d]) + 1.5 * beatB, tb.duration)
                        wait = (von - float(tb.downbeats[d])) if von is not None else 99.0
                        sc = BASE[tech] + exit_sc + dsc - dead - 10 * hold + variety(tech)
                        why = [exit_why]
                        if tech in BEATMIXES:
                            sc += _layer_fit(st_a, st_b, a0, s, b0, d, why)
                        swap_why = (f"low EQ swaps at B bar {low_entry}, where its low end comes up and holds for two bars while A still carries low end"
                                    if low_entry is not None else "bass swapped on the middle bar line")
                        if tech in LOW_EQ_SWAPS and low_entry is not None:
                            sc += 0.75
                        if tech == "filter_swap":
                            why.append(f"{L}-bar filter swap: A thins out to its top end while B comes in "
                                       f"muffled; {swap_why}, B opens on the one")
                            if kd >= 3:
                                sc += 1.0
                                why.append("the filters keep the two keys from clashing")
                            if act_a >= 0.5:
                                sc -= 1.0   # A's voice thins out with its beat: better with an instrumental end
                        elif tech == "drums_in":
                            why.append(f"B's drums alone come in under A for {L} bars; halfway, A finishes its "
                                       "phrase and B's voice takes over, then the rest of B drops on the one as A leaves")
                            if act_b > 0.6:
                                sc += 2.5          # B's voice-led lead-in does not matter: only its drums play
                        elif tech == "drum_bridge":
                            why.append(f"drum bridge: A strips down to its drums, B's drums take over on the middle "
                                       f"bar line, and B's whole song opens on the one ({L} bars)")
                            if act_b > 0.6:
                                sc += 1.5          # only B's drums play before its drop: a voice-led lead-in is fine
                            if kd >= 3:
                                sc += 1.0
                                why.append("drums have no key: the two keys never meet")
                        elif tech == "trade":
                            n_sw = min(L, 4)
                            why.append(f"back and forth: both beats ride together while the voices take turns "
                                       f"{'bar by bar' if L >= 4 else 'every half bar'} over the last {n_sw} bars, "
                                       "then B keeps the mic")
                            if kd >= 3:
                                sc -= 2.0
                        elif tech == "bass_swap":
                            # Two basslines to swap: both songs need one there (Ozan: "songs without bass").
                            if (not vibe_ok or (low_entry is None and (
                                    float(np.min(ta.bar_bass_db[a0:s])) < -10.0
                                    or float(np.min(np.asarray(tb.bar_bass_db)[np.clip(np.arange(b0 + int(L / (2 * r)), d + 2), 0, len(tb.bar_bass_db) - 1)])) < -10.0))):
                                continue
                            why.append(f"{L}-bar bass swap: B rides in under A with low EQ held down; "
                                       f"{swap_why}, then A bows out")
                            if act_a < 0.3:
                                sc += 1.5
                                why.append("A is mostly instrumental here, so the two grooves can ride together")
                            if act_a >= 0.5:
                                sc -= 2.0
                            if kd >= 2:
                                sc -= 2.0
                            if act_b > 0.6:
                                sc -= 2.0
                        elif tech == "blend":
                            b_out = nm and locked and newmoves.bass_out(history, tb, b0, d, lb, fb)
                            if b_out:
                                sc += 0.75       # what a blend that swaps on B's bass entry gets
                            why.append(f"{L}-bar blend; " + ("A's bass goes on the first beat as B comes in with its own"
                                                             if b_out else swap_why))
                            if (locked and r == 1.0 and L in (4, 8, 16)
                                    and st_a.starts_section(a0) and st_b.starts_section(b0)
                                    and st_a.on_phrase(a0, 4) and st_b.on_phrase(b0, 4)):
                                sc += 0.5
                                why.append("both tracks enter the blend on detected section and phrase lines")
                            if act_a < 0.3:
                                sc += 1.0
                                why.append("A is mostly instrumental here, so the two beats can ride together")
                            if kd >= 3 and not (tm and L <= SHORT_EQ_BARS and fit.tempo_gap <= _TP):
                                sc -= 2.0        # a short one on one tempo is what DJs do, and he likes (2026-12-31)
                        elif tech == "ride":
                            if not (_regular(ta, a0, s, tol=0.01) and _regular(tb, b0, d, tol=0.01)):
                                continue    # a ride needs tight grids on both sides, or the beats rub
                            if float(np.min(be)) < -10.0 or float(np.min(ae)) < -10.0:
                                continue    # a quiet bar in the blend: the ride sagged (11-14 dB in tests)
                            if fb is not None and 1 <= d <= len(fb) and fb[d - 1] < EXIT_STOP_DB:
                                continue    # B stops for a beat before its drop while A fades: a hole (Teen Spirit, -40 dB)
                            sc -= 5 * abs(ride_ra - 1)
                            why.append(f"tempo ride: A rides its tempo {100 * (ride_ra - 1):+.1f}% over to B's on its way "
                                       f"out, then a {L}-bar blend; {swap_why}")
                            if act_a < 0.3:
                                sc += 1.0
                            if kd >= 3:
                                sc -= 2.0
                            if act_b > 0.6:
                                sc -= 2.0
                        else:
                            sc += 1.0
                            why.append("mashup: A's beat drops out and A's rapper finishes over B's beat")
                            if kd >= 4:
                                sc -= 1.0
                        if tech in ("blend", "ride", "trade", "bass_swap", "mashup"):
                            # Circle of fifths: both songs' notes overlap here, so the clash grows with
                            # how far apart the keys sit and how long they ride together.
                            span = min(L, 16) / 8.0
                            if kd <= 1:
                                sc += 0.5 * span
                                why.append(f"keys {ta.camelot_str} and {tb.camelot_str} sit side by side on the wheel")
                            elif kd >= 3:
                                sc -= 0.75 * (kd - 2) * span
                        if wait > 2 * 4 * beatB:
                            sc -= 2.0     # B's beat would play long without its voice
                        if tech == "drums_in" and wait > 4 * beatB:
                            sc -= 0.75 * (wait / (4 * beatB) - 1)    # every bar B's voice is late
                        if tech in ("blend", "filter_swap") and act_b > 0.6:
                            sc -= 2.5
                            why.append("B's lead-in is mostly voice, so it comes in thin")
                        # A stop in a bar the move leans on is dead air: A carries the first half
                        # (all of it in a drums-only intro or a trade), B the second.
                        a_to = s if tech in ("drums_in", "trade") else a0 + max(1, L // 2)
                        b_fr = d if tech == "drums_in" else b0 if tech in ("trade", "mashup") else b0 + (d - b0) // 2
                        if (tech != "mashup" and holed(fa, a0, a_to)) or holed(fb, b_fr, d):
                            sc -= HOLE_COST
                            why.append("(one of the songs stops for a beat inside this move)")
                        why.append(dwhy)
                        cands.append(TransitionPlan(
                            tech, a0, b0, L, r, round(hold * 100, 1), kd, round(sc, 2), why + [tempo_why],
                            entry_label=lab, acapella=(tech == "mashup"), a_vox_end=pe, b_vox_on=von,
                            extra={"drop": d, "bang": bang(tb, d) >= BANG_DB,
                                   **({"breath": True} if breath else {}),
                                   **({"bass": "out"} if tech == "blend" and b_out else {}),
                                   **({"bass_swap_b_bar": low_entry} if low_entry is not None
                                      and tech in LOW_EQ_SWAPS else {}),
                                   **({"ride": round(ride_ra, 5)} if tech == "ride" else {})}))

        # ---- loops and echo: A stops at bar s.
        t_L = float(ta.downbeats[s])
        # A's last bar is looped as a beat by rolls and bends: it must have a beat of its own.
        a_beat = not quiet(la, [s - 1], -10.0) and not quiet(fa, [s - 1], -18.0)
        if min(ta.bar_energy_db[s - 2:s]) < -9.0:
            continue
        bar_a = _bar_len(ta, s - 1)

        def fade_quiet(d: int) -> bool:
            """B's lead-in into bar d has no beat to clash with A's (or B starts on its first bar)."""
            nb = max(1, int(round(n_fade * bar_a / _bar_len(tb, d))))
            lead = tb.bar_energy_db[max(0, d - nb):d]
            return not lead or float(np.mean(lead)) < -9.0

        stop_ok, a_end, a_fade = _a_stop(vmA, t_L, beatA)
        breath = False
        if last_look and not stop_ok:
            a_end = _breath(a, t_L - 1.5 * beatA, t_L + 0.08)
            if a_end is not None:
                stop_ok, a_fade, breath = True, 0.08, True
        n_before = len(cands)
        if (locked or ride_ra) and not loose:
            from . import djmoves
            from .levels import inst_bars as _inst_bars
            cands.extend(djmoves.synced_cands(dict(ride=None if locked else ride_ra, switch=switch, style_a=sa, vibe_ok=vibe_ok,
                style_b=sb, inst=_inst_bars,
                BASE=BASE, s=s, ta=ta, tb=tb, vmA=vmA, vmB=vmB, st_a=st_a, st_b=st_b, r=r, regular=_regular,
                fit=fit, bar_a=bar_a, drops=drops, drop_bonus=drop_bonus, exit_sc=exit_sc, exit_why=exit_why,
                variety=variety, hold=hold, kd=kd, a_end=a_end, a_fade=a_fade, tempo_why=tempo_why, quiet=quiet, lb=lb,
                b_on_at=lambda dd: _b_verse_on(vmB, startsB, float(tb.downbeats[dd]),
                                               float(tb.downbeats[dd]) + 2 * _bar_len(tb, dd), tb.duration))))
        a_steady = _regular(ta, max(0, s - 4), s)      # A's grid holds where a loop would be cut from it
        a_tight = a_steady and _regular(ta, max(0, s - 2), s, tol=0.008)   # rolls repeat a bar many times: stricter
        stutter_ok = (phrase_end_in(vmA, t_L - 2 * beatA, t_L + 0.12) is not None
                      and any(ln.end > t_L - 2 * beatA and ln.start < t_L - 0.3 * beatA for ln in vmA.lines)
                      and _crossing_line(vmA, t_L) is None)
        a_quiet_bar = stop_ok and not any(ln.end > t_L - bar_a - 0.3 and ln.start < t_L for ln in vmA.lines)
        b_stab = None
        for d in drops:
            v = next_vox_start(vmB, float(tb.downbeats[d]) - 0.05, float(tb.downbeats[d]) + 2 * beatB)
            if v is not None and _crossing_line(vmB, v - 0.05) is None:
                b_stab = (d, v)
                break
        if not loose and a_steady:
            cands.extend(_lyric_loop_cands(ta, tb, vmA, vmB, s, drops, startsB, stop_ok, a_end, a_fade, bar_a, ra, rb,
                                           r, kd, BASE, exit_sc, exit_why, drop_bonus, variety, tempo_why,
                                           a.words, b.words, lb, locked, a_beat))
        for d, lab in drops.items():
            m, f = _loop_unit(bar_a / ra, _bar_len(tb, d) / rb)
            dsc, dwhy = drop_bonus(d, lab)
            t_d = float(tb.downbeats[d])
            b_raw = t_d - 0.03 if d in glued else _b_vox_on(tb, vmB, t_d)
            b_sc = 1.0 if b_raw is not None else -2.0
            # Where B's voice really opens: its pickup or first line, held back to the next verse start.
            b_on = b_raw if d in glued else _b_verse_on(vmB, startsB, t_d if b_raw is None else b_raw,
                                                        t_d + 2 * _bar_len(tb, d), tb.duration)
            b_steady = _regular(tb, d, min(d + 4, nB))
            if (a_beat and tb.bar_energy_db[min(d, len(tb.bar_energy_db) - 1)] >= -6.0 and not loose and a_tight and b_steady and abs(f - 1) <= MAX_LOOP_STRETCH and (stop_ok or stutter_ok)
                    and BASE["loop_roll"] > OFF_SCORE):
                stut = stutter_ok and abs(f - 1) <= MAX_VOCAL_LOOP_STRETCH
                sc = BASE["loop_roll"] + exit_sc + dsc + b_sc - 15 * abs(f - 1) + variety("loop_roll") + (1.0 if stut else 0.0)
                cands.append(TransitionPlan(
                    "loop_roll", s, d, 0, r, round(abs(f - 1) * 100, 1), kd, round(sc, 2),
                    [exit_why, "A's last words stutter and roll faster" if stut
                     else "A's last bar loops and rolls 1, 1/2, 1/4, 1/8 with a rising high-pass",
                     "B's beat sneaks in under the loop, bass held back", dwhy, tempo_why],
                    entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade,
                    flavor="stutter" if stut else "beat", extra={"m": m}))
            # Cuts land B at full level the moment A stops: B's landing bar must be loud (a soft
            # intro after a hard stop sounds like the music died, v8d).
            b_loud = d < len(tb.bar_energy_db) and tb.bar_energy_db[d] >= -6.0
            sung_in = fit.grade == "poor" and d in opens and b_on is not None and b_on <= t_d + 0.5 * beatB
            if b_loud and not sung_in and quiet(lb, [d], -8.0):
                b_loud = False   # loud only with its voice: the beat alone lands soft
            if b_loud and d < len(vmB.bar_activity) and vmB.bar_activity[d] > 0.6 and (b_on is None or b_on > t_d + beatB):
                b_loud = False   # the bar is loud with B's voice, which is held back: only its beat lands
            if stop_ok:
                if b_loud:
                    hit = bang(tb, d) >= BANG_DB
                    word = a_end is not None and t_L - a_end <= 2 * beatA     # a word just before the cut
                    sc = (BASE["echo_cut"] + exit_sc + dsc + b_sc + variety("echo_cut") + (1.0 if word else 0.0)
                          + (1.0 if loose or not locked else 0.0))
                    cands.append(TransitionPlan(
                        "echo_cut", s, d, 0, r, 0.0, kd, round(sc, 2),
                        [exit_why, "A's last beat" + (" and word" if word else "") + " echo once as B lands on the one under it",
                         dwhy, tempo_why],
                        entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="echo",
                        extra={"bang": hit}))
                    if hit or lab == "hook":
                        sc = (BASE["cut"] + exit_sc + dsc + b_sc + variety("cut") + (1.0 if s in a_bounds else 0.0)
                              + (0.5 if loose or not locked else 0.0))
                        cands.append(TransitionPlan(
                            "cut", s, d, 0, r, 0.0, kd, round(sc, 2),
                            [exit_why, "A finishes its phrase and B's " + ("first hit" if hit else "hook") + " drops on the one",
                             dwhy, tempo_why],
                            entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="cut",
                            extra={"bang": hit}))
                # ease: the soft handover. A's line ends, A eases down a few dB as a low-pass closes in
                # over its last bar or two, a short wash of its last beat rings on, and B comes in on
                # the one a little under full and eases up over a beat. No beats overlap, so it works
                # for any pair, and it is the move for pairs whose tempo or key do not fit.
                b_lands = (d < len(tb.bar_energy_db) and tb.bar_energy_db[d] >= -8.0 and not quiet(lb, [d], -12.0)
                           and (sung_in or not (d < len(vmB.bar_activity) and vmB.bar_activity[d] > 0.6
                                                and quiet(lb, [d], -9.0))))
                if b_lands and BASE.get("ease", OFF_SCORE) > OFF_SCORE:
                    # Never rushed (v14: "a bit fast"): two bars, four for chill and club songs,
                    # unless the bars are long (a slow song's two bars already last 5 s or more).
                    ne = 4 if ((mood.name == "chill" or fam_a == fam_b == "club" or "chill" in (fam_a, fam_b))
                               and bar_a <= 2.6) else 2
                    sc = (BASE["ease"] + exit_sc + dsc + b_sc + variety("ease")
                          + (0.5 if s in a_bounds else 0.0))       # tempo and key fit: compat.adjust
                    cands.append(TransitionPlan(
                        "ease", s, d, ne, r, 0.0, kd, round(sc, 2),
                        [exit_why, f"A eases down over its last {_bars_word(ne)} as its line ends, "
                         "a low-pass closing in, and B eases up from the one", dwhy, tempo_why],
                        entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="ease"))
                # filter_out: the other soft handover. A's low end drains away under a rising
                # high-pass while its highs stay bright, a wash of its last beat rings on, and B
                # drops in on the one. Needs a low end in A to sweep out.
                if (b_lands and BASE.get("filter_out", OFF_SCORE) > OFF_SCORE
                        and not quiet(la, [s - 1], -10.0) and ta.bar_bass_db[s - 1] >= -12.0):
                    nf = 4 if mood.name == "chill" and bar_a <= 2.6 else 2
                    sc = (BASE["filter_out"] + exit_sc + dsc + b_sc + variety("filter_out")
                          + (0.5 if s in a_bounds else 0.0))
                    cands.append(TransitionPlan(
                        "filter_out", s, d, nf, r, 0.0, kd, round(sc, 2),
                        [exit_why, f"A's low end drains away under a rising high-pass over its last "
                         f"{_bars_word(nf)}, and B drops in on the one", dwhy, tempo_why],
                        entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="filter_out"))
                # roll_drop: A's last bar rolls into B's drop. No beatmatch needed.
                # The roll's tail runs in B's rhythm, so B's beat must relate to A's: the same tempo
                # or half or double time within 15%. 161 into 102 BPM rolled at A's speed and then
                # crashed into B's slower beat (Club Bizarre into I Don't Care, v12).
                roll_rel = min(abs(math.log(tb.bpm * k / ta.bpm)) for k in (0.5, 1.0, 2.0))
                if (b_loud and a_beat and a_tight and roll_rel <= math.log(1.15)
                        and BASE.get("roll_drop", OFF_SCORE) > OFF_SCORE):
                    nb = 1 if mood.name == "hype" else 2
                    hit = bang(tb, d) >= BANG_DB
                    sc = (BASE["roll_drop"] + exit_sc + dsc + b_sc + variety("roll_drop")
                          + (1.0 if hit else 0.0))
                    cands.append(TransitionPlan(
                        "roll_drop", s, d, nb, r, 0.0, kd, round(sc, 2),
                        [exit_why, f"A's last bar loops and rolls faster over {nb} bar{'s' * (nb > 1)}, the high-pass "
                         "rising, then B's " + ("first hit" if hit else "drop") + " slams in on the one",
                         dwhy, tempo_why],
                        entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="roll",
                        extra={"bang": hit}))
                # acapella_drop: A's beat drops out under its last sung bar (the voice alone, a riser
                # building under it), and B's drop lands on the one as the line ends. No beatmatch.
                a_sings = (s - 1 < len(vmA.bar_activity) and vmA.bar_activity[s - 1] >= 0.55
                           and a_end is not None and t_L - 1.5 * beatA <= a_end <= t_L + 0.15)
                if b_loud and a_beat and a_sings and BASE.get("acapella_drop", OFF_SCORE) > OFF_SCORE:
                    hit = bang(tb, d) >= BANG_DB
                    sc = (BASE["acapella_drop"] + exit_sc + dsc + b_sc + variety("acapella_drop")
                          + (1.0 if hit else 0.0) + (0.5 if not locked else 0.0))
                    cands.append(TransitionPlan(
                        "acapella_drop", s, d, 1, r, 0.0, kd, round(sc, 2),
                        [exit_why, "A's beat drops out under its last line, the voice alone over a rising sweep, "
                         "then B's " + ("first hit" if hit else "drop") + " lands on the one as the line ends",
                         dwhy, tempo_why],
                        entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="acapella",
                        extra={"bang": hit}))
                # fade: no beatmatch. A fades out over its last bars as B fades in on its own grid,
                # for loose grids, or where one side has no beat to clash with.
                if a_beat and not locked and not loose and b_steady and BASE["bend"] > OFF_SCORE:
                    cands.extend(_bend_cands(ta, tb, s, d, lab, mood, BASE, exit_sc + dsc + b_sc, exit_why, dwhy,
                                             variety, kd, a_end, b_on, a_fade, vmA, a.words, b.words))
                if loose or (not locked and fade_quiet(d)):
                    # B must arrive with something: a fade onto a quiet intro bar leaves the room
                    # 10-15 dB down for seconds (night run: most fade F grades).
                    b_after = tb.bar_energy_db[d:d + 2]
                    b_soft = not b_after or float(np.mean(b_after)) < -9.0
                    sc = (BASE["fade"] + exit_sc + dsc + b_sc + variety("fade") + (2.0 if loose else 0.0)
                          - (2.5 if b_soft else 0.0))
                    cands.append(TransitionPlan(
                        "fade", s, d, n_fade, r, 0.0, kd, round(sc, 2),
                        [exit_why, f"A fades out over its last {n_fade} bar{'s' if n_fade > 1 else ''} as B fades in, "
                         "no beatmatch" + (" (a loose beat grid)" if loose else ""), dwhy, tempo_why],
                        entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor="fade"))
                for tech, what in (("spinback", "A is grabbed and spun back, B slams in on its drop"),
                                   ("brake", "A's turntable is stopped and winds down, B drops")):
                    if BASE[tech] <= OFF_SCORE:
                        continue
                    sc = BASE[tech] + exit_sc + dsc + b_sc + variety(tech) + (1.5 if not locked else 0.0)
                    cands.append(TransitionPlan(
                        tech, s, d, 0, r, 0.0, kd, round(sc, 2), [exit_why, what, dwhy, tempo_why],
                        entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor=tech))
            if stop_ok:
                from . import djmoves
                cands.extend(djmoves.solo_cands(dict(
                    BASE=BASE, s=s, d=d, lab=lab, ta=ta, tb=tb, vmA=vmA, vmB=vmB, st_a=st_a, st_b=st_b, beatA=beatA,
                    bar_a=bar_a, t_L=t_L, hit=bang(tb, d) >= BANG_DB, exit_sc=exit_sc, dsc=dsc, b_sc=b_sc, a_end=a_end,
                    b_on=b_on, a_fade=a_fade, r=r, kd=kd, exit_why=exit_why, dwhy=dwhy, tempo_why=tempo_why,
                    variety=variety, b_loud=b_loud, b_lands=b_lands, a_beat=a_beat, a_tight=a_tight, mood=mood.name,
                    words_a=a.words, regular=_regular, locked=locked, quiet=quiet, lb=lb,
                    b_holed=holed(fb, d - 2, d), a_holed=holed(fa, s - 2, s),
                    a_section_end=s in a_bounds or st_a.ends_section(s))))
            # scratch_in: A's last bar has no voice; B's first word is scratched over it.
            if (BASE["scratch_in"] > OFF_SCORE and locked and not loose and a_steady and b_steady and a_quiet_bar
                    and b_stab is not None and b_stab[0] == d):
                sc = BASE["scratch_in"] + exit_sc + dsc + variety("scratch_in")
                cands.append(TransitionPlan(
                    "scratch_in", s, d, 1, r, 0.0, kd, round(sc, 2),
                    [exit_why, "B's first word is scratched in on the beat over A's last bar", dwhy, tempo_why],
                    entry_label=lab, a_vox_end=a_end, b_vox_on=b_stab[1], a_vox_fade=a_fade,
                    flavor="scratch", extra={"stab": b_stab[1]}))

        if stop_ok and not loose and a_steady and not quiet(la, [s - 1], -10.0) and not quiet(fa, [s - 1], -18.0):
            for d in sorted(b_bounds):
                for n in (4, 8):
                    v0 = d - n
                    if v0 < 0 or d + 1 >= len(tb.downbeats) or not _regular(tb, v0, d):
                        continue
                    t_v0 = float(tb.downbeats[v0])
                    v = next_vox_start(vmB, t_v0 - 1.5 * beatB, t_v0 + 1.0 * beatB)
                    if v is None or _crossing_line(vmB, v - 0.05) is not None:
                        continue
                    if float(np.mean(vmB.bar_activity[v0:d])) < 0.6:
                        continue
                    m, f = _loop_unit(bar_a / ra, _bar_len(tb, v0) / rb)
                    if abs(f - 1) > MAX_LOOP_STRETCH:
                        continue
                    a_off_g = (a_end - t_L) / ra + a_fade if a_end is not None else -99.0
                    if a_off_g + 0.05 > (v - t_v0) / rb:
                        continue
                    sc = BASE["vocal_over_loop"] + exit_sc - 15 * abs(f - 1) + variety("vocal_over_loop")
                    why = [exit_why, f"A's beat loops while B's rapper comes in on their own for {n} bars"]
                    if v0 in hooks_b:
                        sc += 3.0
                        why.append(f"B's hook starts a cappella over A's beat (B bar {v0})")
                    if d in b_bounds:
                        sc += 1.0
                        why.append(f"B's beat drops on its phrase line (B bar {d})")
                    sc -= 1.5 if n == 8 else 0.0
                    sc -= 1.5 if kd >= 4 else 0.0
                    cands.append(TransitionPlan(
                        "vocal_over_loop", s, d, n, r, round(abs(f - 1) * 100, 1), kd, round(sc, 2), why + [tempo_why],
                        entry_label="hook" if v0 in hooks_b else "verse", acapella=True,
                        a_vox_end=a_end, b_vox_on=v - 0.03, a_vox_fade=a_fade, extra={"m": m}))
        if breath:
            for p in cands[n_before:]:
                p.extra["breath"] = True
    if not cands:
        return None
    if any(p.technique not in LAST_RESORT and not unfit(p, fit) for p in cands):
        cands = [p for p in cands if p.technique not in LAST_RESORT]
    if switch is not None:
        # A change of genre is a change of mood in the room: a DJ marks it with a clear break
        # (an ease, a roll into the drop, a filter swap), not a mashup of two styles' voices.
        for p in cands:
            p.score += GENRE_SWITCH.get(p.technique, 0.0)
            p.reasons.append(f"the set switches from {switch[0]} to {switch[1]} here")
    from .mood import SOFT_ADJ, soft
    why_a, why_b = soft(ta, vmA, GENRE_OF.get(ta.path, "")), soft(tb, vmB, GENRE_OF.get(tb.path, ""))
    if why_a or why_b:
        # A ballad or a chill track gets a blend, a bend or an ease, not a roll or a scratch.
        who = (f"{ta.title} ({why_a})" if why_a else "") + (" and " if why_a and why_b else "")             + (f"{tb.title} ({why_b})" if why_b else "")
        for p in cands:
            p.score += SOFT_ADJ.get(p.technique, 0.0)
            p.reasons.append(f"smooth moves only: {who}")
    # Like a DJ: only loop a steady groove (never a fade-out, an outro tail or one boom), and pick the
    # move by how well the two songs fit (tempo, key, genre).
    for p in cands:
        if p.technique in LOOP_SRC:
            lb_ = p.a_start_bar - 1
            if not st_a.can_loop(lb_):
                p.score -= 8.0
                p.reasons.append(f"(A's bar {lb_} is {'a fade' if st_a.fading[min(lb_, nA - 1)] else st_a.label(lb_)}"
                                 ", not a steady groove to loop)")
    # DJ moments (v14, "most transitions are meh"): A's chorus handing straight into B's chorus or
    # drop is the banger switch; verse into verse on a phrase keeps the story going. After two soft
    # handovers in a row, the set is due a showpiece.
    soft_run = len(used) >= 2 and all(u in SOFT_EXITS + LAST_RESORT for u in used[-2:])
    for p in cands:
        # No soft exit out of a dip: when A's own level already falls into the exit bar (a breath
        # at a chorus end), easing it down on top leaves a hole (v14: 25 dB, Not You Too).
        if p.technique in ("ease", "filter_out", "freeze_wash", "scratch_out", "vocal_throw", "fade"):
            xs = int(p.a_start_bar)
            stop = fa is not None and 1 <= xs <= len(fa) and fa[xs - 1] < EXIT_STOP_DB
            if stop or (2 <= xs <= len(ta.bar_energy_db)
                        and ta.bar_energy_db[xs - 1] < ta.bar_energy_db[xs - 2] - DIP_DB):
                p.score -= 8.0 if stop else 4.0
                p.reasons.append("(A already dips into this bar: easing it down would leave a hole)")
        # Where A is almost only voice, stopping it at a breath leaves nothing playing up to the one.
        if p.extra.get("breath") and p.technique not in BLENDS and quiet(la, [int(p.a_start_bar) - 1], -11.0):
            p.score -= 8.0
            p.reasons.append("(A is mostly voice here: stopping it early would leave a hole)")
    for p in cands:
        xs, xd = exit_landing_bar(p)
        lab_x, lab_l = st_a.label(xs - 1), st_b.label(xd)
        if (fit.grade != "poor" and lab_x in ("chorus", "drop") and lab_l in ("chorus", "drop")
                and st_a.ends_section(xs)):
            p.score += MATCH_JUMP
            p.reasons.append(f"A's {lab_x} hands straight into B's {lab_l}")
        elif fit.grade != "poor" and lab_x == lab_l == "verse" and st_a.on_phrase(xs, 4):
            p.score += 0.6
            p.reasons.append("verse into verse on a phrase line")
        # Two soft handovers back to back sound like the same move twice (Ozan, 2026-12-12).
        if used and used[-1] in SOFT_EXITS and p.technique in SOFT_EXITS:
            p.score -= SOFT_TWICE
            p.reasons.append("(the last handover was soft too)")
        if soft_run and p.technique in SHOWPIECES:
            p.score += SHOW_DUE
            p.reasons.append("two soft handovers in a row: time for a moment")
    fit_adjust(cands, fit, mood.name)
    from .ratings import adjust
    adjust(cands, ta.fingerprint, tb.fingerprint, mood.name)    # the listener's thumbs up and down
    try:
        from .judge import adjust as judged
        judged(cands, ta.fingerprint, tb.fingerprint)            # what the judge heard in training
    except Exception:  # noqa: BLE001 - the judge's memory is advice, never a reason to fail a plan
        pass
    try:
        from .movemodel import adjust as predicted
        predicted(cands, ta, tb, vmA, vmB, mood.name, a, b)       # the learned move model
    except Exception:  # noqa: BLE001 - same: advice only
        pass
    for p in cands:
        ae = p.a_vox_end
        if p.technique == "lyric_loop":
            t1 = float(ta.downbeats[p.a_start_bar])
            ae = max((ln.end for ln in vmA.lines if ln.end <= t1 + 0.15), default=None)
        if ae is not None and not _near(endsA, ae, 0.35):
            # On a 4-bar line, after a breath, it is how DJs leave a verse; anywhere else it is a cut.
            line = p.extra.get("breath") and st_a.on_phrase(exit_landing_bar(p)[0], 4)
            p.score -= 3.0 if line else 6.0
            p.reasons.append("(A's verse would stop early here" + (", at a breath on a phrase line)" if line else ")"))
        if p.b_vox_on is not None and not _near(startsB, p.b_vox_on, 0.4):
            p.score -= 3.0
            p.reasons.append("(B's rapper would come in partway through a verse)")
    from . import taste
    taste.adjust(cands, ta, tb, st_b.label, lambda d: bang(tb, d) >= BANG_DB or _power_lift(tb, d) > 0, fit)
    tastemodel.adjust(cands)
    # Real DJs (tools/mixlearn): keep the set's mix of handover kinds near what DJs of the genre
    # use, and do not let one move win every near tie (Ozan, 2026-12-12: "it got repetitive").
    from . import djprior
    djprior.nudge_moves(cands, used, GENRE_OF.get(ta.path, ""), GENRE_OF.get(tb.path, ""))
    for p in cands:
        why_not = unfit(p, fit)
        if why_not:
            p.score -= UNFIT
            p.reasons.append(f"({why_not})")
        if p.technique in LOOP_MOVES:
            late = _sings_after(tb, vmB, int(p.extra.get("drop", p.b_start_bar)))
            if late > 0.6 and st_b.label(int(p.extra.get("drop", p.b_start_bar))) != "drop":
                p.score -= min(1.5, late) if p.technique in ("bend", "lyric_loop") else 5.0 if late > 1.0 else 2 * late
                p.reasons.append(f"(B's voice only starts {late:.1f} s after that drop)")
        if p.technique == "filter_out" and fit.grade != "poor" and fit.tempo_gap <= 0.04 and kd <= 2 and fit.genre_gap != 2:
            p.score -= 3.0
            p.reasons.append("(these songs match: keep the music going instead of filtering A away)")
        if fit.grade == "poor" and p.technique in TRICKS:
            p.score -= 3.0
            p.reasons.append("(songs this far apart need a plain, clean handover, not a trick)")
        if p.technique in LOSE_PICKUP and _mid_line(int(p.b_start_bar)) and int(p.b_start_bar) not in glued:
            p.score -= 6.0
            p.reasons.append("(B's first word starts before the bar and would be lost)")
    if want is not None:                          # the judge turned the first plan down: this move instead
        cands = [p for p in cands if p.technique == want]
        if not cands:
            return None
    best = djprior.pick(cands, seed=f"{ta.fingerprint}:{tb.fingerprint}:{len(history)}:{mood.name}",
                        prev=used[-1] if used else None)
    if unfit(best, fit):
        best.extra["unfit"] = True
    if best.technique not in BLENDS and int(best.b_start_bar) in glued:
        best.extra["voice_on_one"] = True
    if want is None:
        # What to try if the judge hears this one go badly (serve._recover), best first.
        ranked = sorted(cands, key=lambda p: -p.score)
        best.extra["backups"] = [t for t in dict.fromkeys(p.technique for p in ranked if p.score > best.score - BACKUP_GAP
                                                          and not unfit(p, fit)) if t != best.technique][:BACKUPS]
    if DEBUG_CANDS is not None:                  # tools: see what the planner weighed
        DEBUG_CANDS.append(sorted(cands, key=lambda p: -p.score))
    from . import filterecho
    if filterecho.on():
        if filterecho_fits(fit):
            filterecho.take_over(best, ta, tb, vmB, history, mood.name)
    best.reasons.append(f"keys {ta.camelot_str} -> {tb.camelot_str}, Camelot distance {kd}")
    best.reasons.append(f"mood: {mood.name}")
    best.reasons.append(f"{fit.text()}; A leaves its {st_a.label(exit_landing_bar(best)[0] - 1)}, "
                        f"B lands on its {st_b.label(exit_landing_bar(best)[1])}")
    if nm:
        if best.technique in newmoves.TECHS:
            best.extra["voice_in"] = True
        touch = newmoves.pick_touch(best, history, f"{ta.fingerprint}:{tb.fingerprint}", fb)
        if touch:
            best.extra["touch"] = touch
    best.extra["mood"] = mood.name
    best.extra["fit"] = fit.grade
    best.extra["key_rel"] = fit.key_rel
    best.extra["tempo_gap"] = fit.tempo_gap
    return best


# What a pair that does not fit must not get while a clean handover exists (Ozan, 2026-12-31: a bend
# from 137 into 125 BPM and B's drums under A 5% and five keys apart were both "very bad").
BEND_POOR = 6.0           # percent: a loop bent further than this is heard as a mistake
UNFIT = 12.0


def unfit(p, m) -> str:
    """Why this move is wrong for a poor pair ("" when it is fine)."""
    from .compat import BEATS, FANCY, HARMONIC, SHORT_EQ, SHORT_EQ_BARS, TEMPO_PERFECT

    if m.grade != "poor":
        return ""
    t = p.technique
    if t == "bend":
        return f"a {p.stretch_pct:.0f}% bend is too far" if p.stretch_pct > BEND_POOR else ""
    if t not in HARMONIC + BEATS + FANCY:
        return ""
    if t in SHORT_EQ and p.length_bars <= SHORT_EQ_BARS and m.tempo_gap <= TEMPO_PERFECT and m.tempo_k == 1.0:
        return ""             # the short EQ swap DJs use to get past a key clash
    if p.extra.get("ride") and m.key_rel != "clash":
        return ""             # a tempo ride lines the beats up first
    return "both songs would sound together and they do not fit"


def filterecho_fits(m) -> bool:
    """Filter Echo's silence is for songs that do not blend: a tempo or key clash, or two styles far
    apart. "Everything was matching, why echo throw with silence" (Ozan, 2026-12-31)."""
    return m.grade == "poor" or m.genre_gap == 2


def _bars_word(n: int) -> str:
    return {1: "bar", 2: "two bars", 4: "four bars"}.get(int(n), f"{int(n)} bars")


BEATMIXES = ("blend", "bass_swap")      # a filter swap thins both sides, so it may layer full parts
FULL = ("chorus", "drop")
SPARE = ("intro", "outro", "breakdown")


def _layer_fit(st_a, st_b, a0: int, s: int, b0: int, d: int, why: list[str]) -> float:
    """A beatmix works best where one of the two songs is mostly beats (an intro, an outro, a
    breakdown) and sounds messy where two full choruses or drops play over each other (Rock The
    Dancefloor, Step Three: "having just drums playing on one track, or even both, works better
    than trying to mix more melodic musical sections together")."""
    la = [st_a.label(i) for i in range(a0, s)]
    lb = [st_b.label(i) for i in range(b0, d)]
    if not la or not lb:
        return 0.0
    full_a = sum(x in FULL for x in la) / len(la)
    full_b = sum(x in FULL for x in lb) / len(lb)
    spare = max(sum(x in SPARE for x in la) / len(la), sum(x in SPARE for x in lb) / len(lb))
    if full_a >= 0.5 and full_b >= 0.5:
        why.append("(two full sections would play over each other)")
        return -1.2
    if spare >= 0.75 and st_b.label(d) != "intro":     # never a reason to land in a long intro
        why.append("one song is down to its beat while the other comes in")
        return 0.5
    return 0.0


def exit_landing_bar(p: TransitionPlan) -> tuple[int, int]:
    """A's bar where it hands over and B's bar where it lands, for any move."""
    s, d = int(p.a_start_bar), int(p.b_start_bar)
    if p.technique in BLENDS:
        s += int(p.length_bars)
        d = int(p.extra.get("drop", d))
    return s, d


def _bend_cands(ta, tb, s, d, lab, mood, BASE, base_sc, exit_why, dwhy, variety, kd, a_end, b_on, a_fade,
                vmA, words_a, words_b) -> list[TransitionPlan]:
    """A's instrumental loops on the beats before its exit bar while the loop's speed moves
    smoothly to B's tempo; B drops on the beat as the last pass ends. A's voice is already done.
    Bends of up to MAX_BEND use a bar or two of A, in the direction the tempo goes when one
    fits; beyond that, a 3:2 or 2:3 loop that already lasts a whole number of B's bars (no
    audible bend)."""
    j = ta.bar_beat_index(s)
    t_L, bar_b = float(ta.downbeats[s]), _bar_len(tb, d)
    even, triplet = [], []
    for rel, q, k in BEND_UNITS:
        if j - q < 0 or not _regular(ta, max(0, s - 2), s):
            continue
        f = (t_L - float(ta.beats[j - q])) / (k * bar_b)      # loop speed at the end of the bend
        if rel in (1.5, 2.0 / 3.0):
            if abs(f - 1) <= MAX_HOLD:
                triplet.append((abs(math.log(f)), rel, q, k, f))
        elif MAX_HOLD < 1 - f <= MAX_BEND or MAX_HOLD < f - 1 <= MAX_BEND_UP:
            even.append((abs(math.log(f)), rel, q, k, f))
    if not (even or triplet):
        return []
    # Bend the way the tempo really goes: into a slower song the loop slows down.
    # Never against it: slowing a loop down and then dropping into a faster song sounds wrong.
    even = [o for o in even if (o[4] < 1) == (tb.bpm < ta.bpm)]
    # 3:2 and 2:3 loops line up on paper but sound like a polyrhythm (listening test, Diskoteka
    # into PRAHOSMUKACHKA, 2026-12-07): big tempo gaps go to an echo out instead.
    triplet = []
    if not even:
        return []
    _, rel, q, k, f = min(even or triplet)
    if even:
        flavor = "slowdown" if f < 1 else "speedup"
        from .mood import fit_bars
        passes = max(2, round(fit_bars(mood.bend_s, _bar_len(ta, max(0, s - 1)), most=mood.bend_bars) * 4 / q))
        what = (f"A's last {q // 4} bar{'s' if q > 4 else ''} loop and {'slow down' if f < 1 else 'speed up'} "
                f"smoothly by {100 * abs(f - 1):.0f}% over {passes * q // 4} bars to B's tempo, B drops on the beat")
    else:
        flavor = "3:2" if rel > 1 else "2:3"
        passes = max(2, round(4 / k))
        what = (f"A's last {q} beats loop as a {flavor} against B ({q} of A's beats fill {k} of B's "
                f"bar{'s' if k > 1 else ''}), B drops on the beat")
    sc = BASE["bend"] + base_sc + variety("bend") + 3.0 - 1.5 * abs(math.log(f))
    why = [exit_why, what, dwhy, f"tempos {ta.bpm:.0f} and {tb.bpm:.0f} BPM: the loop carries one into the other"]
    out = [TransitionPlan("bend", s, d, passes, rel, round(100 * abs(f - 1), 1), kd, round(sc, 2), why,
                          entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor=flavor,
                          extra={"beats": q, "b_bars": k, "passes": passes, "stems": "inst"})]
    # With A's voice in the loop: only whole lines inside it, a word that B answers right as it
    # comes in, and B's voice starting on or after its drop (never under A's looped voice).
    src0 = float(ta.beats[j - q])
    inside = [ln for ln in vmA.lines if ln.end > src0 + 0.05 and ln.start < t_L - 0.05]
    if inside and all(ln.start >= src0 - 0.05 and ln.end <= t_L + 0.12 for ln in inside)             and b_on is not None and b_on >= float(tb.downbeats[d]) - 0.05:
        bonus, why_w = _word_bonus(words_a, words_b, src0, t_L, b_on)
        if bonus:
            out.append(TransitionPlan(
                "bend", s, d, passes, rel, round(100 * abs(f - 1), 1), kd, round(sc + bonus, 2),
                [exit_why, what.replace("loop and", "loop with their words and"), why_w, dwhy, why[-1]],
                entry_label=lab, a_vox_end=a_end, b_vox_on=b_on, a_vox_fade=a_fade, flavor=flavor,
                extra={"beats": q, "b_bars": k, "passes": passes, "stems": "full"}))
    return out


def _word_bonus(words_a, words_b, a0: float, a1: float, b_on: float) -> tuple[float, str]:
    """Score for landing B's first words on a word A has just been looping (0 if no match)."""
    from .words import best_match, words_in

    sc, wa, wb, kind = best_match(words_in(words_a, a0, a1), words_in(words_b, b_on - 0.1, b_on + 2.5))
    if sc < 0.45:
        return 0.0, ""
    return round(6.0 * sc, 2), f"word match: A's looped \"{wa.text}\" lands on B's \"{wb.text}\" ({kind})"


# How A's line is played before B's drop, in bars, for 2 and 4 bars of loop (the last half bar
# is the scratch). Each entry plays the start of the line for that long, so short ones roll.
LYRIC_SHAPES = {
    2: [("build", [1, 0.25, 0.125, 0.125]), ("halves", [0.5, 0.5, 0.25, 0.25]), ("line", [1, 0.5])],
    4: [("build", [1, 1, 0.5, 0.5, 0.25, 0.125, 0.125]), ("tease", [1, 1, 1, 0.25, 0.125, 0.125]),
        ("halves", [1, 0.5, 0.5, 0.5, 0.5, 0.25, 0.25])],
}


def _vox_gap(vm, t: float, tol: float = 0.12) -> bool:
    """True if the voice pauses at t: no line runs over it, or t sits on a breath or a pause
    between phrases (within tol)."""
    if not any(ln.start < t - 0.03 and ln.end > t + 0.03 for ln in vm.lines):
        return True
    if any(abs(b - t) <= tol for b in vm.breaks):
        return True
    return any(e - tol <= t <= n + tol for e, n in vm.phrases)


def _seam(vm, t0: float, length: float, beat: float) -> float | None:
    """A loop start at or up to a beat before t0 where both ends of a loop of this length fall
    in the singer's breath, closest to t0; None if there is none."""
    pts = sorted({t0} | set(vm.breaks) | {nx - 0.03 for _, nx in vm.phrases} | {ln.start - 0.03 for ln in vm.lines})
    ok = [x for x in pts if t0 - beat <= x <= t0 + 0.05 and _vox_gap(vm, x) and _vox_gap(vm, x + length)]
    return min(ok, key=lambda x: abs(x - t0)) if ok else None


def _new_move_ok(tech, ta, tb, vmA, vmB, a0, s, b0, d, L, kd, lb) -> bool:
    """Extra conditions for the drums-only intro and the back and forth."""
    from .levels import quiet
    from .stems import has_drums

    if tech == "drums_in":
        # B's lead-in must have a beat to bring in, and its drums must be split out.
        # They must be heard, too: in a song whose lead-in has no drums, A played on without its
        # voice over nothing (B's drums 45 dB down, 2026-12-29).
        if not (has_drums(tb.path) and b0 >= 0 and not quiet(lb, range(b0, d), -14.0)):
            return False
        dr = _drum_bars(tb)
        return dr is None or (d > b0 and float(np.min(dr[b0:d], initial=0.0)) >= -9.0)
    if tech == "drum_bridge":
        # Both songs' drums split out, room for a strip-down, and drums that really play on the
        # bars they carry: B's intro drums can be sparse or silent (v13: a 36 dB hole).
        from .levels import inst_bars
        if not (L >= 4 and has_drums(ta.path) and has_drums(tb.path) and b0 >= 0
                and not quiet(inst_bars(ta), range(a0, s), -10.0) and not quiet(lb, range(b0, d), -14.0)):
            return False
        da, db_ = _drum_bars(ta), _drum_bars(tb)
        if da is None or db_ is None:
            return False
        ka = da[a0:a0 + L // 2 + 1]
        kb = db_[b0 + L // 4:d]
        return len(ka) > 0 and len(kb) > 0 and float(ka.min()) >= -8.0 and float(kb.min()) >= -8.0
    # trade: both sides loud on every bar they take, and keys that do not fight.
    n = min(L, 4)
    ea = ta.bar_energy_db[s - n:s]
    eb = tb.bar_energy_db[max(0, d - n):d]
    return (kd <= 3 and len(ea) == n and len(eb) == n and min(ea) >= -8.0 and min(eb) >= -8.0
            and d - n >= 0 and not quiet(lb, range(d - n, d), -12.0))


_DRUM_BARS: dict[str, np.ndarray | None] = {}


def _drum_bars(ta) -> np.ndarray | None:
    """Per-bar level of a song's drum stem, in dB against its own loud bars (90th percentile), so
    0 is a full drum bar and -20 is drums barely there. Cached next to the stems."""
    fp = ta.fingerprint
    if fp in _DRUM_BARS:
        return _DRUM_BARS[fp]
    from .stems import drums_path, stems_dir

    f = stems_dir() / f"{fp}_drumbars.npy"
    n = max(0, len(ta.downbeats) - 1)
    v = None
    try:
        if f.exists():
            v = np.load(f)
            if v.shape != (n,):
                v = None
        if v is None:
            import soundfile as sf

            x, sr = sf.read(str(drums_path(ta.path)), dtype="float32", always_2d=True)
            x = x.mean(1)
            db = np.asarray(ta.downbeats, float)
            rms = np.array([np.sqrt(np.mean(x[int(db[k] * sr):max(int(db[k] * sr) + 1, int(db[k + 1] * sr))] ** 2) + 1e-12)
                            for k in range(n)])
            lv = 20 * np.log10(rms + 1e-9)
            v = (lv - np.percentile(lv, 90)).astype(np.float32) if n else lv
            np.save(f, v)
    except Exception:  # noqa: BLE001 - no stem or unreadable: the move is not planned
        v = None
    _DRUM_BARS[fp] = v
    return v


def _lyric_loop_cands(ta, tb, vmA, vmB, s, drops, startsB, stop_ok, a_end, a_fade, bar_a, ra, rb, r, kd,
                      BASE, exit_sc, exit_why, drop_bonus, variety, tempo_why, words_a, words_b,
                      lb=None, locked=True, a_beat=True) -> list[TransitionPlan]:
    """A's last bar is one clean line. It loops and keeps changing (whole, halves, a roll) while
    the room waits for B; on B's drop the line is scratched and the mixer goes fully to B.
    Under the loop plays B's own lead-in when it is a usable beat, otherwise A's beat loops on
    under a closing filter. That second form never plays the two beats together, so it works
    for any two tempos: each song keeps its own, and B simply lands on its drop."""
    from .levels import quiet

    if not stop_ok or s < 2:
        return []
    beatA = 60.0 / ta.bpm
    t0, t1 = float(ta.downbeats[s - 1]), float(ta.downbeats[s])
    # The loop is one bar long and its seams must fall in the singer's breath (between lines, at
    # a phrase pause, or a breath inside a long line); anything else loops a cut-off word. The
    # seam may sit up to a beat before the bar line (a pickup), so the loop keeps its place on
    # the beat while its words stay whole.
    if vmA.bar_activity[s - 1] < 0.5:
        return []
    bar = t1 - t0
    seam = _seam(vmA, t0, bar, beatA)
    if seam is None:
        return []
    t0, t1 = seam, seam + bar
    stab = next_vox_start(vmA, t0 - 0.05, t0 + beatA)
    if stab is None:
        return []

    def sung(a: float, b: float) -> float:
        """Share of [a, b) covered by A's sung lines."""
        return sum(max(0.0, min(ln.end, b) - max(ln.start, a)) for ln in vmA.lines) / max(b - a, 1e-6)

    if sung(t0, t1) < 0.5:
        return []                     # a few words and a lot of air: the loop would stutter on gaps
    halves_ok = sung(t0, t0 + 0.5 * (t1 - t0)) >= 0.85
    out = []
    for d, lab in drops.items():
        if d + 2 >= len(tb.downbeats):
            continue
        m, f = _loop_unit(bar_a / ra, _bar_len(tb, d) / rb) if locked else (1, 1.0)
        if m != 1 or abs(f - 1) > MAX_VOCAL_LOOP_STRETCH or not _regular(tb, max(0, d - 4), min(d + 4, tb.n_bars)):
            continue
        dsc, dwhy = drop_bonus(d, lab)
        for n in (2, 4):
            # B's lead-in can play under the loop if it is a beat without a voice (on a shared tempo).
            lead = (locked and d - n >= 0 and not quiet(lb, range(d - n, d), -12.0)
                    and float(np.mean(tb.bar_energy_db[d - n:d])) >= -12.0
                    and next_vox_start(vmB, float(tb.downbeats[d - n]), float(tb.downbeats[d]) - 0.1) is None)
            if not lead and not a_beat:
                continue              # A's own bar has a beat stop: its loop would play the hole
            under = "b" if lead else "a"
            shapes = [sh for sh in LYRIC_SHAPES[n] if sh[0] != "halves" or halves_ok]
            shape, pat = shapes[(s * 7 + d * 3 + n) % len(shapes)]
            sc = (BASE["lyric_loop"] + exit_sc + dsc - 15 * abs(f - 1) + variety("lyric_loop")
                  - (1.5 if kd >= 4 and lead else 0.0) - (0.5 if n == 4 else 0.0) + (0.5 if lead else 0.0))
            von = next_vox_start(vmB, float(tb.downbeats[d]) - 0.05, tb.duration)
            bonus, why_w = _word_bonus(words_a, words_b, t0, t1, von) if von is not None else (0.0, "")
            how = {"build": "loops, then rolls faster and faster", "halves": "is chopped into halves and quarters",
                   "line": "loops, then its first half repeats", "tease": "loops three times, then rolls"}[shape]
            out.append(TransitionPlan(
                "lyric_loop", s, d, n, r, round(abs(f - 1) * 100, 1), kd, round(sc + bonus, 2),
                [exit_why, f"A's last line {how} over {'B building up' if lead else 'its own filtered beat'}, "
                 f"then gets scratched right into B's drop, mixer full on B",
                 why_w or "B comes in on its drop", dwhy, tempo_why],
                entry_label=lab, acapella=True, a_vox_end=t1, b_vox_on=von, a_vox_fade=a_fade,
                flavor="scratch", extra={"m": m, "stab": stab, "pat": pat, "under": under, "shape": shape,
                                         "seam": t0}))
    return out


def structure_bars(c: TrackContext) -> set[int]:
    """Bars where the song's structure turns: section starts, and the start and end of every
    time each hook comes round (a verse ends where a hook starts and starts where it ends)."""
    out = set(_section_starts(c.ta))
    for h in c.hooks:
        n = h.end_bar - h.start_bar
        for h0 in (h.start_bar, *h.repeats):
            out.update((h0, h0 + n))
    return {x for x in out if 0 <= x <= c.ta.n_bars}


def verse_marks(vm, ta, bound_bars) -> tuple[np.ndarray, np.ndarray]:
    """(verse ends, verse starts), track seconds: where a run of lines finishes or begins.
    A run breaks at a pause of a bar or more, or where the song's structure turns
    (a section line, or a hook starting or ending) between two lines. The next line may start
    up to 1.5 beats before the turn: a pickup into the new part."""
    bar = 4 * 60.0 / ta.bpm
    bt = np.array([float(ta.downbeats[b]) for b in bound_bars if 0 <= b < len(ta.downbeats)])
    lines = sorted(vm.lines, key=lambda ln: ln.start)
    ends, starts = [], [lines[0].start] if lines else []
    for k, ln in enumerate(lines):
        nxt = lines[k + 1].start if k + 1 < len(lines) else None
        if nxt is None:
            ends.append(ln.end)
            break
        turn = len(bt) and np.any((bt >= ln.end - 0.5 * bar) & (bt <= nxt + 0.375 * bar))
        if nxt - ln.end >= bar or turn:
            ends.append(ln.end)
            starts.append(nxt)
    return np.asarray(ends), np.asarray(starts)


def entry_marks(vm, ta, bound_bars) -> np.ndarray:
    """Where an incoming song's voice may come in, track seconds: the start of a verse, or any
    line that starts as a new part starts (from a 1.5-beat pickup before a structure turn to one
    beat after it). Whatever B sang before that point is never heard, so only the part start
    matters, not how the previous line ended."""
    _, starts = verse_marks(vm, ta, bound_bars)
    beat = 60.0 / ta.bpm
    bt = np.array([float(ta.downbeats[b]) for b in bound_bars if 0 <= b < len(ta.downbeats)])
    parts = [ln.start for ln in vm.lines if len(bt) and np.any((ln.start >= bt - 1.5 * beat) & (ln.start <= bt + beat))]
    return np.unique(np.concatenate([starts, parts])) if parts else starts


def _near(xs: np.ndarray, t: float, tol: float) -> bool:
    return bool(len(xs)) and float(np.min(np.abs(xs - t))) <= tol


def _holed(fl, b0: int, b1: int) -> bool:
    """A stop in one of the bars b0..b1-1, one this song does not have all the time (levels.inst_floor)."""
    v = fl[max(0, b0):max(0, b1)]
    return bool(len(v)) and float(np.min(v)) < min(HOLE_DB, float(np.median(fl)) - HOLE_REL)


def _voice_off(A, p, t: float) -> None:
    """Close A's voice at global time t, unless it already stopped before that: a second envelope
    would lift it back up from its breath to the bar line."""
    if p.a_vox_end is None or float(A.to_global(p.a_vox_end)) >= t - 0.1:
        A.add_env("vox", [(t - 0.02, 1.0), (t, 0.0)])


def _breath(c, t0: float, t1: float, gap: float = 0.25) -> float | None:
    """The last moment in [t0, t1] (track seconds) where c's singer is between two words: a breath,
    a pause, or a gap in the transcribed words. None if the voice runs right through."""
    vm = c.vm
    xs = list(vm.breaks) + [e for e, _ in vm.phrases] + [ln.end for ln in vm.lines]
    ws = c.words or []
    xs += [w.end + 0.03 for w, n in zip(ws, ws[1:]) if n.start - w.end >= gap]
    xs = [x for x in xs if t0 <= x <= t1]
    return float(max(xs)) if xs else None


def _a_rest(vm, ends: np.ndarray, w0: float, w1: float) -> tuple[bool, float | None]:
    """Where A's voice rests for a handover whose window is [w0, w1], track seconds.
    Returns (ok, end of A's last verse or hook, or None if A has sung nothing yet).
    A rests at the latest verse end before w1; whatever A would sing next is not played, so
    that next line must not start before the window (A's beat never plays on alone with its
    voice missing)."""
    past = ends[ends <= w1 + 0.15] if len(ends) else ends
    if not len(past):
        return not any(ln.start < w1 for ln in vm.lines), None
    e = float(past.max())
    nxt = min((ln.start for ln in vm.lines if ln.start > e + 0.01), default=None)
    return nxt is None or nxt >= w0 - 0.05, e


def _b_verse_on(vm, starts: np.ndarray, t: float, limit: float, end: float) -> float | None:
    """Where B's voice opens: its first line at or after t, or, if that line is partway through
    a verse, the next verse start as long as it comes by limit (B's lines before it are held
    back while B is still the incoming deck)."""
    v = next_vox_start(vm, t, end)
    if v is None or _near(starts, v, 0.4):
        return v
    later = starts[(starts > v) & (starts <= limit)] if len(starts) else starts
    return float(later.min()) if len(later) else v


def lock_span(p: TransitionPlan, ta, tb) -> tuple[float, float]:
    """(A track time where A must already be at the shared tempo,
        B track time until which B must stay at it)."""
    if p.technique in BLENDS:
        a_lock = _bar_time(ta, max(0, p.a_start_bar - 2))
        b_lock = _bar_time(tb, p.extra["drop"] + 2)
    else:
        a_lock = _bar_time(ta, max(0, p.a_start_bar - 3))
        b_lock = _bar_time(tb, p.b_start_bar + 2)
    return a_lock, b_lock


# --------------------------------------------------------------------------- the timeline

def _switch(genres, i: int, j: int) -> tuple[str, str] | None:
    if not genres:
        return None
    gi, gj = genres[i], genres[j]
    return (gi, gj) if gi and gj and gi.lower() != gj.lower() else None


def plan_order(tracks, ctx, mood_name: str = "normal", log=print, genres: list[str] | None = None,
               parallel: bool = False, journey=()) -> list[int]:
    """Prep before the set: try every pair of songs with the real move planner, then pick the
    running order with the best transitions that also follows the mood's energy shape.
    Exact (dynamic programming over subsets) up to 13 songs, greedy plus 2-opt above that."""
    from .genre import fill as fill_genres
    genres = fill_genres(tracks, ctx, genres)
    GENRE_OF.clear()
    if genres:
        GENRE_OF.update({tr.path: g for tr, g in zip(tracks, genres) if g})
    from .mood import MOODS, arc_target, track_energy

    n = len(tracks)
    if n < 2 or (n == 2 and not journey):
        return list(range(n))
    mood = MOODS["normal" if mood_name == "auto" else mood_name]
    arc = journey or {"auto": "wave"}.get(mood_name, mood.arc)
    energy = track_energy(tracks)
    q = np.full((n, n), -15.0)       # quality of the best move from i into j
    for i in range(n):
        for j in range(n):
            if i != j:
                p = plan_move(ctx[i], ctx[j], [], junction(tracks[i], tracks[j]), mood, switch=_switch(genres, i, j))
                if p is not None:
                    # Order for blends and mashups: a pair that only allows a trick is a weaker pair.
                    # A pair whose best is a soft handover weaker still: those are for pairs that
                    # fit nothing else, and a set full of them is "too much ease" (2026-12-12).
                    q[i, j] = min(p.score, 12.0) - (0.0 if p.technique in BLENDS + ("lyric_loop", "vocal_over_loop")
                                                    else 5.0 if p.technique in SOFT_EXITS else 3.0)
    cost = -q
    w_arc = 12.0 if journey else (0.0 if arc == "steady" else 2.5)

    def pos_cost(k: int, j: int) -> float:
        return w_arc * (energy[j] - arc_target(k / (n - 1), arc)) ** 2

    from .compat import match as fit_match
    from .genre import genre_gap
    FIT_COST = {"perfect": -1.0, "good": 0.0, "poor": 2.5}
    GAP_SHARE = {0: 0.35, 1: 0.7, 2: 1.0, -1: 1.0}
    fitc = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            if i != j:
                fitc[i, j] = FIT_COST[fit_match(tracks[i], tracks[j], genres[i], genres[j]).grade]

    # Key and tempo always count (Ozan, 2026-12-12), plus what real DJs play next (tools/mixlearn):
    # the learned log-odds, centred per song so only the comparison between next songs matters.
    from . import djprior
    djc = np.zeros((n, n))
    sc = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            if i != j:
                djc[i, j] = HARMONIC_W * djprior.harmonic_cost(tracks[i], tracks[j])
                sc[i, j] = djprior.order_score(tracks[i], tracks[j], energy[i], energy[j])
    for i in range(n):
        others = [j for j in range(n) if j != i]
        djc[i, others] -= LEARNED_W * (sc[i, others] - sc[i, others].mean())

    def step(i: int, j: int) -> float:
        sw = _switch(genres, i, j)
        c = cost[i, j] + fitc[i, j] + djc[i, j] + (GENRE_STEP * GAP_SHARE[genre_gap(*sw)] if sw else 0.0)
        if arc == "steady":
            c += 1.5 * abs(energy[i] - energy[j])
        return c

    if n <= 13:
        full = (1 << n) - 1
        INF = float("inf")
        dp = np.full((1 << n, n), INF)
        par = np.full((1 << n, n), -1, dtype=int)
        for j in range(n):
            dp[1 << j, j] = pos_cost(0, j)
        for m in range(1, full + 1):
            k = bin(m).count("1")
            for j in range(n):
                v = dp[m, j]
                if v == INF or not (m >> j) & 1:
                    continue
                for nx in range(n):
                    if (m >> nx) & 1:
                        continue
                    m2 = m | (1 << nx)
                    c = v + step(j, nx) + pos_cost(k, nx)
                    if c < dp[m2, nx]:
                        dp[m2, nx], par[m2, nx] = c, j
        j, m, order = int(np.argmin(dp[full])), full, []
        while j >= 0:
            order.append(j)
            j, m = int(par[m, j]), m & ~(1 << j)
        order = order[::-1]
    elif genres and len({g.lower() for g in genres if g}) > 1:
        # Big set with genres: each genre is a block, ordered inside by its own plan; the blocks
        # follow the mood's energy shape (quietest genre first for a rising set).
        blocks: dict[str, list[int]] = {}
        for k, g in enumerate(genres):
            blocks.setdefault((g or "").lower(), []).append(k)
        seq = sorted(blocks.values(), key=lambda ix: float(np.mean(energy[ix])))
        if arc == "wave" and len(seq) > 2:
            seq = seq[0::2] + seq[1::2][::-1]          # up to the peak, then back down
        order = []
        for ix in seq:
            sub = plan_order([tracks[k] for k in ix], [ctx[k] for k in ix], mood_name, log=lambda *_: None)
            order += [ix[k] for k in sub]
    else:
        order = _order_big(n, step, pos_cost)
    good = sum(q[order[k], order[k + 1]] > 0 for k in range(n - 1))
    log(f"order for mood {mood_name}: {good} of {n - 1} transitions score well, energy "
        + " ".join(f"{energy[i]:+.1f}" for i in order))
    return order


def _order_big(n: int, step, pos_cost, budget_s: float = 4.0) -> list[int]:
    """Running order for a set too big for the exact search: greedy, then 2-opt on the full cost
    (moves, fit, key and tempo, genre, the mood's energy shape), within a time budget."""
    import time

    C = np.array([[step(i, j) if i != j else 0.0 for j in range(n)] for i in range(n)])
    P = np.array([[pos_cost(k, j) for k in range(n)] for j in range(n)])    # P[song, position]
    ks = np.arange(n)

    def total(o) -> float:
        o = np.asarray(o)
        return float(C[o[:-1], o[1:]].sum() + P[o, ks].sum())

    first = int(np.argmin(P[:, 0]))
    order, left = [first], set(range(n)) - {first}
    while left:
        k = len(order)
        nxt = min(left, key=lambda j: C[order[-1], j] + P[j, k])
        order.append(nxt)
        left.remove(nxt)
    best = total(order)
    t0 = time.time()
    improved = True
    while improved and time.time() - t0 < budget_s:
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                c = total(cand)
                if c < best - 1e-9:
                    order, best, improved = cand, c, True
            if time.time() - t0 >= budget_s:
                break
    return order


VIBE_MIX_S = 35.0    # full vibe mix: the most any song plays, from its landing to its exit
VIBE_MIN_S = 15.0    # and the least, even when no move fits inside the window (Ozan: 15 to 35 s)
VIBE_BLEND_S = 7.0   # the longest blend: a short slice of a half-minute play, not most of it
VIBE_OFF_PHRASE = 3.0   # extra cost of leaving off a 4-bar line: short plays did it in a third of handovers
VIBE_PHRASE_S = 8.6  # ...but one whole phrase where it fits in this: two bars at 128 BPM were over in 3.7 s
VIBE_BEST_BONUS = 6.0   # landing on B's best hook outweighs a slightly nicer move elsewhere


def vibe_best_hook(hooks):
    """The part of a song the full vibe mix plays: of the parts that are clearly hooks (at least
    60% of the top hook score), the loudest and fullest one, the hype part, not merely the most
    repeated line (Ozan, 2026-12-18: "most time it doesnt get the best part, like the hype part")."""
    if not hooks:
        return None
    top = max(h.score for h in hooks)
    return max((h for h in hooks if h.score >= 0.6 * top), key=lambda h: (h.energy_db, h.score))


def vibe_mix_mood(mood, max_play_s: float = VIBE_MIX_S):
    """A mood for the full vibe mix (experimental): every song plays 20 to 30 seconds, lands on
    its hook where it can, and hands over with short blends so the set keeps moving."""
    # A gentle pull toward the target exit: inside the window the best move wins, not the
    # closest bar to 24 seconds.
    return replace(mood, max_play_s=float(max_play_s), min_play_s=0.6 * max_play_s, play_from=0.0,
                   blend_max_s=min(mood.blend_max_s, VIBE_BLEND_S), hook_bonus=mood.hook_bonus + 3.0,
                   hooks_before_exit=99, exit_slope=0.04)


def _switches() -> tuple:
    """The optional rules that are on: a pair planned without them is planned again."""
    from . import filterecho, newmoves, tastemodel
    return (*(("taste",) if tastemodel.on() else ()), *(("new",) if newmoves.on() else ()), *((filterecho.MOVE,) if filterecho.on() else ()))


def build_live_mix(tracks, ctx, mood_name: str = "normal", reuse: dict | None = None,
                   genres: list[str] | None = None, moods: list[str | None] | None = None,
                   creativity: int = 50, choice: tuple[int, str] | None = None, set_length: int = 0,
                   pool=None, max_play_s: float = 0.0, _shrink: dict | None = None):
    """Plan every transition onto one timeline. reuse: a dict kept between replans of the same
    set; a pair of songs that meets again with the same landing bar and mood keeps its move, so a
    request or an added song changes only its neighbours (and only they are rendered again).
    pool and set_length: the whole set, queued songs included, so energy and the auto mood's place
    in the set match however much of it is planned yet. creativity is accepted and not used: the
    0.5.1 planner won the blind listening test of 2026-12-17 against the tuned one, 7 to 1.
    choice: (transition, technique) plans that one again with that move (a backup, when the judge
    turned the first one down); ValueError when it does not work there."""
    from .genre import fill as fill_genres
    genres = fill_genres(tracks, ctx, genres)
    GENRE_OF.clear()
    if genres:
        GENRE_OF.update({tr.path: g for tr, g in zip(tracks, genres) if g})
    import copy

    from .mood import auto_mood, get, track_energy
    from .render import Deck, Mix, Transition
    from .smooth import smooth

    n = len(tracks)
    J = [junction(tracks[i], tracks[i + 1]) for i in range(n - 1)]
    if pool is not None and len(pool) > 1:
        ref = dict(zip((t.path for t in pool), track_energy(pool)))
        energy = np.array([ref.get(t.path, 0.0) for t in tracks], dtype=float)
    else:
        energy = track_energy(tracks) if n > 1 else np.zeros(n)
    plans: list[TransitionPlan | None] = []
    history: list[TransitionPlan] = []
    # Full vibe mix: the set opens on the first song's best hook, not its intro.
    start_bar = 0
    if max_play_s > 0 and ctx[0].hooks:
        top = vibe_best_hook(ctx[0].hooks)
        first_occ = min((top.start_bar, *top.repeats))
        if 0 < first_occ < tracks[0].n_bars - 8 and first_occ < len(tracks[0].downbeats):
            start_bar = int(first_occ)
    for i in range(n - 1):
        if moods and i < len(moods) and moods[i]:
            mood = get(moods[i])              # the deck's focus picked this mood from here on
        elif mood_name == "auto":
            mood = auto_mood((i + 0.5) / max(1, n - 1, set_length - 1), energy[i], energy[i + 1])
        else:
            mood = get(mood_name)
        full_mood = None
        if max_play_s > 0:
            mood = vibe_mix_mood(mood, max_play_s)
            if _shrink and i in _shrink:     # this song ran long last pass: a tighter window
                full_mood = mood
                mood = replace(mood, max_play_s=_shrink[i], min_play_s=min(mood.min_play_s, 0.6 * _shrink[i]))
        a_from = start_bar if i == 0 else plans[-1].extra.get("drop", plans[-1].b_start_bar)
        sw = _switch(genres, i, i + 1)
        rkey = (*_switches(), tracks[i].fingerprint, tracks[i + 1].fingerprint, int(a_from), mood.name, sw,
                GENRE_OF.get(tracks[i].path, ""), GENRE_OF.get(tracks[i + 1].path, ""))
        if max_play_s > 0:
            rkey += (("max_play", float(mood.max_play_s)),)
        want = choice[1] if choice is not None and choice[0] == i else None
        if want is None and reuse is not None and rkey in reuse:
            p, Ji = copy.deepcopy(reuse[rkey])
            J[i] = Ji
            plans.append(p)
            history.append(p)
            continue
        p = None
        from .mood import soft
        soft_pair = max_play_s <= 0 and bool(soft(tracks[i], ctx[i].vm, GENRE_OF.get(tracks[i].path, ""))
                                             or soft(tracks[i + 1], ctx[i + 1].vm, GENRE_OF.get(tracks[i + 1].path, "")))
        first = bad = None
        for frac in (1.0, 0.6, 0.0):   # relax the minimum play time before giving up on a clean move
            # Also look earlier in A: a verse that ends before the usual exit window beats a cut verse.
            # An earlier exit only when no clean move exists in the song's last stretch.
            for pf in (mood.play_from, min(mood.play_from, 0.5)):
                p = plan_move(ctx[i], ctx[i + 1], history, J[i],
                              replace(mood, min_play_s=mood.min_play_s * frac, play_from=pf), a_from=a_from,
                              switch=sw, want=want)
                if p is not None and p.extra.get("unfit"):   # look earlier in A before settling for it
                    if bad is None or p.score > bad.score:
                        bad = p
                    p = None
                    continue
                # A soft song keeps looking for a smooth move before it settles for a club trick.
                if p is not None and soft_pair and p.technique in HARD_MOVES:
                    first = first or p
                    p = None
                    continue
                if p is not None:
                    break
            if p is not None:
                break
        if want is not None and p is None:
            raise ValueError("That move does not work here.")
        if p is None and not soft_pair:
            p = first        # (a soft pair falls through to the plain fade below instead)
        if p is None and max_play_s > 0:
            # Full vibe mix: a plain fade is no showcase. Look again over a wider stretch of A
            # (10 to 45 s) before giving up on a real move.
            # A song re-planned in a tighter window that finds nothing there keeps its full one:
            # a real move a few seconds long beats a fade on time.
            base = full_mood or mood
            if full_mood is not None:
                p = plan_move(ctx[i], ctx[i + 1], history, J[i], full_mood, a_from=a_from, switch=sw)
            if p is None:
                wide = replace(base, min_play_s=10.0, max_play_s=1.3 * base.max_play_s)
                p = plan_move(ctx[i], ctx[i + 1], history, J[i], wide, a_from=a_from, switch=sw)
        if p is None:
            # Still nothing: let A's voice stop at a breath, so the set gets a real handover (B's
            # beat coming in under A) and not a plain fade.
            p = plan_move(ctx[i], ctx[i + 1], history, J[i],
                          full_mood or replace(mood, min_play_s=0.0, play_from=min(mood.play_from, 0.5)),
                          a_from=a_from, switch=sw, last_look=True)
            if p is not None and soft_pair and p.technique in HARD_MOVES:
                p = None
        if bad is not None and (p is None or p.extra.get("unfit") and p.score < bad.score):
            p = bad
        if p is None:
            # Nothing clean fits: A plays until its voice is done, then fades out over two bars
            # while B starts from its top on its own tempo.
            ta, vm = tracks[i], ctx[i].vm
            last = max((ln.end for ln in vm.lines), default=None)
            db = np.asarray(ta.downbeats, float)
            s = ta.n_bars - 8 if last is None else int(np.searchsorted(db, last + 0.1))
            # ...but never past the end of A's music (a grid can run on after the song has stopped).
            ea = np.asarray(ta.bar_energy_db, float)
            loud = np.nonzero(ea >= -12.0)[0]
            if len(loud):
                s = min(s, int(loud[-1]) + 1)
            s = int(np.clip(s, 8, ta.n_bars))
            if max_play_s > 0:
                # Full vibe mix: the fade starts on A's time, not after its last line.
                land = float(ta.downbeats[min(int(a_from), len(ta.downbeats) - 1)])
                cap = int(np.searchsorted(db, land + mood.max_play_s - 2 * 240.0 / max(60.0, ta.bpm)))
                s = int(np.clip(min(s, cap), int(a_from) + 2, ta.n_bars))
            # Nor on a bar where A stops for a beat: step back to one that plays through.
            from .levels import inst_floor
            fl = inst_floor(ta)
            if fl is not None:
                s = next((x for x in range(s, max(int(a_from) + 2, s - 5), -1)
                          if x - 1 < len(fl) and fl[x - 1] >= EXIT_STOP_DB), s)
            # B lands on its first loud bar (not a silent opening), its quieter start under A's fade.
            eb = tracks[i + 1].bar_energy_db
            d0 = next((k for k in range(min(9, len(eb))) if eb[k] >= -6.0), 0)
            hb = vibe_best_hook(ctx[i + 1].hooks) if max_play_s > 0 else None
            if hb is not None:
                # Full vibe mix: even a plain fade brings B in on its hype part, not its top.
                occ = min((hb.start_bar, *hb.repeats))
                if 0 < occ < tracks[i + 1].n_bars - 8:
                    d0 = int(occ)
            p = TransitionPlan("fade", s, d0, 2, 1.0, 0.0, 0, -99.0,
                               ["no clean exit found: A plays until its voice is done, then fades out "
                                "as B comes in" + (" on its first full bar" if d0 else " at its top")],
                               a_vox_end=last, flavor="fade")
            J[i] = {"r": 1.0, "ra": 1.0, "rb": 1.0, "locked": False}
        if p.extra.get("ride"):
            J[i] = {**J[i], "ra": float(p.extra["ride"]), "rb": 1.0, "locked": True}
        if (p.technique not in SYNCED and not p.extra.get("synced")) or p.extra.get("under") == "a":
            # Nothing plays on a shared beat: A keeps whatever tempo it is at (no drift before it
            # leaves) and B starts at its own.
            if J[i]["locked"]:
                p.reasons = [w if not w.startswith("both held") else "each song keeps its own tempo" for w in p.reasons]
            J[i] = {**J[i], "ra": None, "rb": 1.0, "locked": False}
        if reuse is not None:
            reuse[rkey] = copy.deepcopy((p, J[i]))
        plans.append(p)
        history.append(p)

    # Rates per deck: in (shared with the previous song) and out (shared with the next, or None
    # to stay at the incoming rate).
    rate_in = [1.0] + [J[i]["rb"] for i in range(n - 1)]
    rate_out = [J[i]["ra"] for i in range(n - 1)] + [None]
    rate_in[0] = rate_out[0] if rate_out[0] is not None else 1.0
    rate_out = [ro if ro is not None else ri for ri, ro in zip(rate_in, rate_out)]
    spans = [lock_span(plans[i], tracks[i], tracks[i + 1]) for i in range(n - 1)]

    def ramp(i: int) -> tuple[float, float]:
        t = tracks[i]
        r0 = spans[i - 1][1] if i > 0 else 0.0
        r1 = spans[i][0] if i < n - 1 else t.duration
        if r1 - r0 < 2.0:
            mid = 0.5 * (r0 + r1)
            r0, r1 = mid - 1.0, mid + 1.0
        return r0, r1

    decks: list[Deck] = []
    t0 = tracks[0]
    r0, r1 = ramp(0)
    t_open = float(t0.downbeats[start_bar]) if start_bar else 0.0
    decks.append(Deck(t0, in_start=t_open, in_end=t0.duration, use_stems=True,
                      anchors=tempo_map(t0, rate_in[0], rate_out[0], r0, r1, t_open, 0.0)))
    transitions = []
    last_tease = -TEASE_EVERY
    last_riser = -RISER_EVERY
    for i in range(n - 1):
        A, b, p = decks[-1], tracks[i + 1], plans[i]
        bd, ts, te = attach(A, b, p, ctx[i + 1].vm, ctx[i].vm, rate_in[i + 1], rate_out[i + 1], ramp(i + 1), J[i])
        _voice_on_one(bd, b, p)
        _voice_lands(A, bd, b, p)
        # Where B's drop (its landing bar) sits in the set: what the checks and the UI time against.
        sw_i = _switch(genres, i, i + 1)
        if sw_i:
            p.extra["switch"] = list(sw_i)
        p.extra["t_drop"] = float(bd.to_global(b.downbeats[min(p.extra.get("drop", p.b_start_bar), len(b.downbeats) - 1)]))
        if i - last_tease >= TEASE_EVERY and _tease(A, bd, ctx[i], ctx[i + 1], p, ts):
            last_tease = i
        if _smooth_edges(A, bd, b, p, ts, te, rate_in[i + 1], allow_riser=i - last_riser >= RISER_EVERY):
            last_riser = i
        # For the judge (movequality.judge_plan): the mix alone does not say a voice is missing.
        p.extra["voice_wait"] = voice_wait(bd, ctx[i + 1].vm, p)
        p.extra["rolls"] = [[round(x / lp.unit, 3) for x in lp.pattern] for lp in (*A.loops, *bd.loops)
                            if lp.bend is None and lp.stems != "vox" and ts - 0.1 <= lp.start and lp.end <= p.extra["t_drop"] + 0.1]
        transitions.append(Transition(len(decks) - 1, len(decks), p, ts, te))
        decks.append(bd)
    try:
        from .remix import remix_set
        remix_set(decks, transitions, ctx, mood_name, energy=energy)
    except Exception as e:  # noqa: BLE001 - remix moments are extras: a failure must not stop the set
        print(f"remix moments skipped: {e}")
    mix = smooth(Mix(decks, transitions), mood_name)
    if max_play_s > 0 and _shrink is None:
        # Full vibe mix: a loop or roll after A's exit bar adds time the window cannot see. Measure
        # how long each song is really heard (landing to the next landing) and plan the songs
        # that ran long once more, with their window cut by the overshoot.
        lands = [0.0] + [float(t.plan.extra["t_drop"]) for t in mix.transitions]
        # (a Filter Echo's echoes and silence are meant: not song time)
        heard = [h - t.plan.extra.get("added_s", 0.0) for h, t in zip(np.diff(lands), mix.transitions)]
        over = {k: max(VIBE_MIN_S + 4.0, 2.0 * max_play_s - h - 2.0)
                for k, h in enumerate(heard) if h > max_play_s + 3.0}
        if over:
            return build_live_mix(tracks, ctx, mood_name, reuse, genres, moods, creativity, choice, set_length,
                                  pool, max_play_s, _shrink=over)
    return mix


# --------------------------------------------------------------------------- moves onto the timeline

TEASE_EVERY = 3      # at most one teaser in this many transitions: a trick, not a habit


def _tease(A, bd, ca, cb, p, t_start: float) -> bool:
    """A teaser: two bars of B's hook, voice only, sung over an instrumental stretch of A some
    bars before the switch, so the room hears what is coming. Needs keys that sit together, a
    near-shared tempo and two bars of A with a beat and no voice. Returns True if one was placed."""
    from .levels import inst_bars, quiet
    from .render import Loop

    a, b, vmA, vmB = A.ta, bd.ta, ca.vm, cb.vm
    if vmA is None or vmB is None or p.key_distance > 3 or not cb.hooks:
        return False
    src = None
    for h in cb.hooks:                               # the first hook whose line loops cleanly
        hb = h.start_bar
        if hb + 2 >= len(b.downbeats) or float(np.mean(vmB.bar_activity[hb:hb + 2])) < 0.6:
            continue
        L2 = float(b.downbeats[hb + 2] - b.downbeats[hb])
        sm = _seam(vmB, float(b.downbeats[hb]), L2, 60.0 / b.bpm)
        if sm is not None:
            src = (sm, sm + L2)
            break
    if src is None:
        return False
    lead = float(b.downbeats[hb]) - src[0]             # a pickup before the hook's bar line
    la = inst_bars(a)
    end_bar = int(np.searchsorted(a.downbeats, float(A.to_track(t_start)))) - 4
    # B's two hook bars fill 1, 2 or 4 of A's bars, whichever is closest in tempo (half and
    # double time count), and must fit within 12%.
    k0 = max(end_bar - 2, 1)
    bar_g = float(A.to_global(a.downbeats[k0 + 1]) - A.to_global(a.downbeats[k0]))
    nb = min((1, 2, 4), key=lambda q: abs(math.log((src[1] - src[0]) / (q * bar_g))))
    if abs((src[1] - src[0]) / (nb * bar_g) - 1) > 0.12:
        return False
    for k in range(end_bar - nb, max(int(0.5 * a.n_bars), 2), -1):
        if k + nb >= len(a.downbeats):
            continue
        if max(vmA.bar_activity[k:k + nb]) > 0.25 or quiet(la, range(k, k + nb), -10.0):
            continue
        j0, j1 = a.bar_beat_index(k), a.bar_beat_index(k + nb)
        ba = vmA.beat_activity[max(0, j0 - 1):j1 + 1]
        if not len(ba) or max(ba) > 0.3:
            continue                                   # A sings somewhere in there: no room
        g0, g1 = float(A.to_global(a.downbeats[k])), float(A.to_global(a.downbeats[k + nb]))
        lead_g = lead * (g1 - g0) / (src[1] - src[0])
        lp = Loop(src[0], src[1], "vox", g0 - lead_g, [g1 - g0], g1 - g0)
        lp.hp = [(g0 - lead_g, 0.25)]
        bd.loops.append(lp)
        p.extra["tease"] = [g0, g1]
        p.reasons.append(f"teaser: B's hook line is sung over A's beat {round((t_start - g1) / ((g1 - g0) / nb))} bars before the switch")
        return True
    return False

def _power_curve(t0: float, t1: float, rising: bool, n: int = 8) -> list[tuple[float, float]]:
    """Equal-power fader move from t0 to t1 (sine in, cosine out): the sum of two songs
    crossing this way stays at one loudness instead of dipping in the middle."""
    u = np.linspace(0.0, 1.0, n + 1)
    g = np.sin(0.5 * np.pi * u) if rising else np.cos(0.5 * np.pi * u)
    return [(float(t0 + (t1 - t0) * x), float(v)) for x, v in zip(u, g)]


def _smooth_edges(A, bd, b, p: TransitionPlan, ts: float, te: float, b_rate_in: float, allow_riser: bool) -> bool:
    """Smooth in and smooth out around a trick that ends on B's drop (see SMOOTH). Blends and
    fades already cross over gently and are left alone. Returns True if a riser was placed."""
    from .levels import inst_bars, quiet
    from .render import Platter

    tech = p.technique
    if tech in BLENDS or tech in ("fade", "acapella_drop"):
        return False
    m = SMOOTH.get(p.extra.get("mood", "normal"), SMOOTH["normal"])
    t_D = float(p.extra.get("t_drop", te))
    d = int(p.extra.get("drop", p.b_start_bar))
    beat_b = 60.0 / (b.bpm * b_rate_in)
    # Smooth out: the loop that ends on the drop rings on under B.
    for lp in A.loops:
        if abs(lp.end - t_D) < 0.06 and lp.stems != "vox" and m["tail"] > 0:
            lp.tail = m["tail"]
            p.extra["tail"] = True
    # Smooth in, at B's tempo: tricks whose last bar already runs on B's grid.
    synced_end = (tech == "bend" or (tech == "roll_drop" and abs(_roll_unit(p, A, b, b_rate_in) - 4 * beat_b) < 0.01))
    drop = float(b.downbeats[min(d, len(b.downbeats) - 1)])
    if (synced_end and m["swell"] and d >= 1 and bd.in_start >= drop - PRE - 1e-3 and not bd.env["gain"]
            and not quiet(inst_bars(b), [d - 1], -12.0) and _env_at(bd.env["vox"], t_D - m["swell"] * beat_b) < 0.01):
        t_sw = t_D - m["swell"] * beat_b
        bd.in_start = max(0.0, float(bd.to_track(t_sw)))
        bd.add_env("gain", [(x, 0.55 * v) for x, v in _power_curve(t_sw, t_D - 0.004, rising=True)] + [(t_D, 1.0)])
        if not bd.env["low"]:
            bd.add_env("low", [(t_sw, 0.0), (t_D - 0.004, 0.0), (t_D, 1.0)])
        p.extra["swell"] = True
        p.reasons.append(f"B's last {m['swell']} beat{'s' * (m['swell'] > 1)} before its drop rise in under the trick, bass held for the one")
        return False
    # Smooth in, at any tempo: a noise riser into the drop.
    # filter_out into B's hook or drop is a build (v14, "make the soft moves a moment"): the
    # high-pass sweep and a noise riser carry the room into B's big hit.
    build = tech == "filter_out" and str(p.entry_label) in ("hook", "chorus", "drop")
    if allow_riser and m["riser"] > 0 and (tech in ("roll_drop", "cut", "echo_cut", "loop_roll") or build):
        t0 = max(ts, t_D - 8 * beat_b) if t_D - ts > 2 * beat_b else t_D - 4 * beat_b
        if t_D - t0 > 0.3:
            A.platters.append(Platter("riser", t0, t_D - t0, _root_hz(A.ta), gain=m["riser"]))
            p.extra["riser"] = True
            p.reasons.append("a noise sweep builds into B's drop")
            return True
    return False


def _env_at(pts: list[tuple[float, float]], t: float) -> float:
    if not pts:
        return 1.0
    return float(np.interp(t, [q[0] for q in pts], [q[1] for q in pts]))


def _roll_unit(p, A, b, b_rate_in: float) -> float:
    """The bar length roll_drop's fast end runs at (B's bar when the tempos relate)."""
    rolls = [lp for lp in A.loops if abs(lp.end - float(p.extra.get("t_drop", 0.0))) < 0.06]
    return float(rolls[-1].unit) if rolls else 0.0


def _fade_a_before(A, vmA, a_end: float | None, limit_g: float) -> None:
    """A's vocal stem fades in the breath after its last phrase, before its next line or
    before limit_g (where A stops), so a new line is never chopped."""
    if a_end is None:
        return
    a_end_g = float(A.to_global(a_end))
    nxt = [ln.start for ln in vmA.lines if ln.start > a_end + 0.01]
    f1 = limit_g
    if nxt:
        f1 = min(f1, float(A.to_global(nxt[0])) - 0.02)
    if f1 >= limit_g - 0.01:
        return          # nothing new starts before A stops: keep ad-libs to the end
    f1 = max(f1, a_end_g + 0.02)
    A.add_env("vox", [(max(a_end_g, f1 - 0.3), 1.0), (f1, 0.0)])


def _vox_floor(bd, b, p) -> float:
    """Where the plan says B's own singing starts (global), but never more than 2 s after
    B's drop: a glued "line" can put that start a minute away while B sings all along."""
    d = int(p.extra.get("drop", p.b_start_bar))
    drop_g = float(bd.to_global(b.downbeats[min(d, len(b.downbeats) - 1)]))
    return min(float(bd.to_global(p.b_vox_on)) - 0.15, drop_g + 2.0)


def _voice_on_one(bd, b, p) -> None:
    """B lands on a chorus sung without a breath: its voice opens cleanly on the bar, no slow fade."""
    if p.extra.get("voice_on_one") and bd.env.get("vox"):
        t = float(bd.to_global(b.downbeats[int(p.extra.get("drop", p.b_start_bar))]))
        bd.env["vox"] = [(t - 0.03, 0.0), (t, 1.0)]


# Moves where A is gone when B drops: beats after the drop at which B's voice is open at the latest.
# _open_voice waits for the next line or breath, up to 2.5 s, and B played on without its singer:
# "after a loop there is always an awkward silence on the drop, only then the vocal starts"
# (Ozan, 2026-12-31; measured 0.5 to 2.2 s). A word joined on the one is a cut; a mute is a hole.
VOICE_LANDS = {"roll_drop": 0, "bend": 0, "loop_roll": 0, "lyric_loop": 0, "vocal_over_loop": 0, "acapella_drop": 0,
               "stutter_in": 0, "gate_chop": 0, "scratch_out": 0, "drop_swap": 0, "reverse_in": 0, "cut": 0,
               "echo_cut": 0, "ease": 0, "filter_out": 0, "vocal_throw": 1, "freeze_wash": 2}


def _voice_lands(A, bd, b, p) -> None:
    """B's voice is open on the drop (VOICE_LANDS), unless A is still singing its last word."""
    pts, wait = bd.env.get("vox"), VOICE_LANDS.get(p.technique)
    if not pts or wait is None:
        return
    drop = int(p.extra.get("drop", p.b_start_bar))
    t = float(bd.to_global(b.downbeats[drop]))
    if wait and drop + 1 < len(b.downbeats):
        t += wait * (float(bd.to_global(b.downbeats[drop + 1])) - t) / 4
    if p.technique == "acapella_drop" and p.a_vox_end is not None:
        t = max(t, float(A.to_global(p.a_vox_end)) + 0.05)
    if _env_at(pts, t + 0.03) < 0.99:
        bd.env["vox"] = [q for q in pts if q[0] < t - 0.03 and q[1] <= 0.0] + [(t - 0.03, 0.0), (t, 1.0)]


VOICE_OVER = 0.7         # level of A's looping beat under B's voice (3 dB down)
LOOP_MOVES = ("roll_drop", "bend", "loop_roll", "lyric_loop", "vocal_over_loop", "stutter_in", "gate_chop",
              "scratch_out", "acapella_drop")


def _sings_after(tb, vmB, d: int) -> float:
    """Seconds from B's bar d to its first sung word (its own tempo); 0 for a song nobody sings in."""
    ba = np.asarray(getattr(vmB, "beat_activity", ()))
    if not len(ba) or d >= len(tb.downbeats):
        return 0.0
    j, t = tb.bar_beat_index(d), float(tb.downbeats[d])
    on = np.nonzero(ba[j:] > 0.4)[0]
    if len(on) and on[0] <= 1 and not any(ln.start < t + 0.15 and ln.end > t + 0.1 for ln in vmB.lines):
        nxt = min((ln.start for ln in vmB.lines if ln.start >= t + 0.1), default=t)     # finer than a beat
        return max(0.0, float(nxt) - t) if nxt - t < 4.0 else 0.0
    return float(tb.beats[min(j + int(on[0]), len(tb.beats) - 1)] - tb.downbeats[d]) if len(on) else 0.0


def voice_wait(bd, vmB, p) -> float:
    """Seconds in the first two bars after the drop where B sings in its own song but is muted here."""
    pts, ba = bd.env.get("vox"), np.asarray(getattr(vmB, "beat_activity", ()))
    beats = np.asarray(bd.ta.beats)
    if not pts or not len(ba) or len(beats) < 2:
        return 0.0
    b, t = bd.ta, float(p.extra["t_drop"])
    d = int(p.extra.get("drop", p.b_start_bar))
    g = np.arange(t, float(bd.to_global(b.downbeats[min(d + 2, len(b.downbeats) - 1)])), 0.05)
    i = np.clip(np.searchsorted(beats, bd.to_track(g) + 0.02) - 1, 0, len(ba) - 1)
    shut = np.interp(g, [q[0] for q in pts], [q[1] for q in pts]) < 0.5
    return round(float(np.sum(shut & (ba[i] > 0.4))) * 0.05, 2)


def _open_voice(B, vmB, b_from: float) -> float:
    """Open B's vocal stem at its first line start, breath or pause between phrases at or after
    global b_from; returns the global time. The line list can glue a whole verse into one "line"
    (Stay With Me: 19.6 to 123.3 s), and waiting for its end muted B's voice for 103 s (v12, "only
    the melody"), so breaths count too, and the voice never waits more than VOX_WAIT_MAX: with no
    pause that soon it fades in over half a second from b_from."""
    tb = max(float(B.to_track(b_from)), B.in_start)
    nxt = next_vox_start(vmB, tb, B.ta.duration)
    gaps = [x for x in vmB.breaks if x >= tb] + [nx - 0.03 for _, nx in vmB.phrases if nx - 0.03 >= tb]
    if gaps and (nxt is None or min(gaps) < nxt - 0.03):
        nxt = min(gaps) + 0.03
    if nxt is None or nxt - tb > VOX_WAIT_MAX:
        von = max(float(B.to_global(tb)), b_from)
        B.add_env("vox", [(von, 0.0), (von + 0.5, 1.0)])
        return von
    von = max(float(B.to_global(nxt - 0.03)), b_from)
    B.add_env("vox", [(von - 0.02, 0.0), (von, 1.0)])
    return von


def _hand_voice(A, B, vmA, vmB, a_end: float | None, b_from: float, fade_a: bool = True,
                at: float | None = None) -> float:
    """B's voice opens at its first phrase or line start at or after global b_from; A's
    vocal stem fades in the pause right before that (or before A's own next line).
    at: open B's voice exactly there instead (newmoves)."""
    if at is None:
        von = _open_voice(B, vmB, b_from)
    else:
        von = at
        B.add_env("vox", [(von - 0.03, 0.0), (von + 0.03, 1.0)])
    if not fade_a:
        return von
    a_end_g = float(A.to_global(a_end)) if a_end is not None else -1e9
    f1 = von - 0.05
    if a_end is not None:
        nxt_a = [ln.start for ln in vmA.lines if ln.start > a_end + 0.01]
        if nxt_a:
            f1 = min(f1, float(A.to_global(nxt_a[0])) - 0.02)
        f1 = max(f1, a_end_g + 0.02)
    f0 = max(a_end_g, f1 - 0.3)
    A.add_env("vox", [(f0, 1.0), (f1, 0.0)])
    return von


def attach(A, b, p: TransitionPlan, vmB, vmA, b_rate_in, b_rate_out, b_ramp, J):
    from .render import Deck, Loop, Platter

    a = A.ta
    eps = 0.004
    tech = p.technique
    p.extra.pop("t_bass_swap", None)
    if p.extra.get("breath") and p.a_vox_end is not None:
        t_b = float(A.to_global(p.a_vox_end))        # A's voice stops at its breath, not mid word
        A.add_env("vox", [(t_b, 1.0), (t_b + 0.08, 0.0)])

    def make_b(anchor_track: float, anchor_global: float, in_start: float) -> "Deck":
        anchors = tempo_map(b, b_rate_in, b_rate_out, b_ramp[0], b_ramp[1], anchor_track, anchor_global)
        return Deck(b, in_start=in_start, in_end=b.duration, anchors=anchors, use_stems=True)

    if tech in BLENDS:
        a0, L, b0, d = p.a_start_bar, p.length_bars, p.b_start_bar, p.extra["drop"]
        G0, G1 = float(A.to_global(a.downbeats[a0])), float(A.to_global(a.downbeats[a0 + L]))
        bd = make_b(float(b.downbeats[b0]), G0, float(b.downbeats[b0]))
        # Lock B's drop exactly onto A's exit bar (the grids can differ by a few ms over 8 bars).
        G_drop = float(bd.to_global(b.downbeats[d]))
        if 0.002 < abs(G_drop - G1) < 0.01 * (G1 - G0):
            bd.anchors = [(t, G0 + (g - G0) * (G1 - G0) / (G_drop - G0)) if g <= G_drop else (t, g + (G1 - G_drop))
                          for t, g in bd.anchors]
        span = G1 - G0

        def voice_at(a_end_g: float, b_from: float) -> float | None:
            if not p.extra.get("voice_in"):
                return None
            from .newmoves import voice_at as at
            return at(bd, vmB, d, a_end_g, b_from, p)

        # The bass swaps on the middle bar line, unless B is still quiet there (a soft intro):
        # then A keeps its bass until the first bar where B plays loud, or A's taken-out bass
        # leaves the mix sagging for seconds.
        k_sw = L // 2
        if tech != "mashup":
            r_ab = (d - b0) / max(1, L)
            for k in range(L // 2, L):
                kb = int(b0 + k * r_ab)
                # B's bass has to be there on every bar from the swap to its drop: one loud bar with
                # a bare one after it took the floor out for two seconds (2026-12-29).
                rest = b.bar_bass_db[kb:max(kb + 1, d)]
                if (kb < len(b.bar_energy_db) and b.bar_energy_db[kb] >= -6.0
                        and (not len(rest) or min(rest) >= -12.0)):
                    k_sw = k
                    break
            else:
                # No bass in B before its drop: A keeps its own up to the one, and B's lands there.
                k_sw = L if tech in ("blend", "filter_swap") else L - 1
        tm = float(A.to_global(a.downbeats[a0 + k_sw]))
        hb = 0.5 * span / (4 * L)
        if tech in LOW_EQ_SWAPS:
            low_entry = p.extra.get("bass_swap_b_bar")
            if low_entry is not None and b0 < low_entry < d:
                mapped = float(bd.to_global(b.downbeats[low_entry]))
                if G0 + hb <= mapped <= G1 - hb:
                    tm = mapped
            p.extra["t_bass_swap"] = tm
            if tech in ("blend", "filter_swap"):
                # Nor may A thin out while B stops: a second of silence before B's drop with A
                # already filtered away was the emptiest moment of a set (2026-12-29).
                from .levels import inst_floor
                fl = inst_floor(b)
                if fl is not None and _holed(fl, b0 + (d - b0) // 2, d):
                    k_sw = L
        late = k_sw == L                    # the basses change over on B's drop
        if late:
            p.reasons = [r.replace("bass swapped on the middle bar line", "bass swapped on B's drop") for r in p.reasons]
        A.in_end = float(a.downbeats[a0 + L]) + 0.01
        if tech in ("double_drop", "juggle"):
            from .djmoves import attach_blend
            attach_blend(A, bd, b, p, vmA, vmB, G0, G1, tm, hb)
            return bd, G0, G1
        if tech == "ride":
            tech = "bass_swap" if L >= 8 else "blend"      # A already rode to B's tempo: a plain blend now
        if tech == "drums_in":
            # B's drums alone ride under A (kick light, no voice), then everything of B lands on
            # the one while A's bass goes and A leaves over one beat.
            # The handover is spread out instead of flipping on the one: B's music rises over the
            # last two beats, the basses cross over half a beat, and A fades over two beats ("at
            # the last second it switched up so fast", 2026-12-18).
            beat_g = span / (4 * L)
            bd.add_env("rest", [(G1 - 2 * beat_g, 0.0), (G1 - 0.5 * beat_g, 0.6), (G1, 1.0)])
            bd.add_env("gain", [(G0, 0.0), (G0 + 0.5 * span, 0.6), (G1 - 2 * beat_g, 0.8), (G1, 1.0)])
            bd.add_env("low", [(G0, 0.25), (G1 - 0.5 * beat_g, 0.35), (G1, 1.0)])
            bd.add_env("vox", [(G0, 0.0)])
            A.add_env("low", [(G1 - 0.5 * beat_g, 1.0), (G1, 0.0)])
            A.add_env("gain", [(G1 - beat_g, 1.0), (G1 + 2 * beat_g, 0.0)])
            A.in_end = float(A.to_track(G1 + 2 * beat_g)) + 0.01
            # The voices swap halfway: A finishes a phrase around the middle of the move and its
            # voice fades there (its music plays on), and B's lyrics come in with B's next line
            # (v11: "the second it mixed them in half it could have released the lyrics").
            a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else G0
            b_from = max(a_end_g + 0.1, G0 + 0.25 * span)
            _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=True)
            return bd, G0, G1
        if tech == "drum_bridge":
            # A strips down to its drums over the first quarter (its voice can finish over them), B's
            # drums fade in under A's with their kick held back, the drums swap across the middle bar
            # line (A leaves there), B's drums ride alone, and B's whole song opens over the last two
            # beats, full on the one.
            beat_g = span / (4 * L)
            q = 0.25 * span
            A.add_env("rest", [(G0, 1.0), (G0 + q, 0.35)])        # A thins to its drums, a little music left
            A.add_env("gain", [(tm - beat_g, 1.0), (tm + beat_g, 0.0)])
            A.in_end = float(A.to_track(tm + beat_g)) + 0.01
            bd.add_env("rest", [(G0, 0.0), (tm - beat_g, 0.0), (tm + beat_g, 0.3), (G1 - 2 * beat_g, 0.4), (G1, 1.0)])
            bd.add_env("gain", _power_curve(G0 + q, tm + beat_g, rising=True))
            bd.add_env("low", [(G0, 0.2), (tm - beat_g, 0.2), (tm + beat_g, 1.0)])
            bd.add_env("vox", [(G0, 0.0)])
            a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else G0
            b_from = max(a_end_g + 0.1, tm)
            if p.b_vox_on is not None:
                b_from = max(b_from, min(_vox_floor(bd, b, p), G1))
            _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=True)
            return bd, G0, G1
        if tech == "trade":
            # Call and response: both beats ride together as in a blend (B fades up, the bass
            # swaps on the middle bar line, A fades down), so the level never moves; only the
            # voices take turns over the last bars, A, B, A, B, then B keeps the mic.
            # (v11: trading whole songs dipped the level and jumped back at the end.)
            n = min(L, 4)
            T0 = float(A.to_global(a.downbeats[a0 + L - n]))
            slot = (G1 - T0) / 4
            vf = 0.04                                   # a short vocal fade at each turn
            bd.add_env("gain", _power_curve(G0, G0 + 0.5 * span, rising=True))
            bd.add_env("low", [(tm - hb, 0.0), (tm + hb, 1.0)])
            bd.add_env("mid", [(G0, 0.6), (tm, 1.0)])
            A.add_env("low", [(tm - hb, 1.0), (tm + hb, 0.0)])
            A.add_env("mid", [(tm, 1.0), (G1, 0.6)])
            A.add_env("gain", _power_curve(G1 - 0.5 * span, G1, rising=False))
            va, vb = [(T0 - vf, 1.0)], [(G0, 0.0), (T0 - vf, 0.0)]
            for k in range(4):
                t0 = T0 + k * slot
                a_on = k % 2 == 0
                va += [(t0, 1.0 if a_on else 0.0), (t0 + slot - vf, 1.0 if a_on else 0.0)]
                vb += [(t0, 0.0 if a_on else 1.0), (t0 + slot - vf, 0.0 if a_on else 1.0)]
            va += [(G1, 0.0)]
            vb += [(G1, 1.0)]
            A.add_env("vox", va)
            bd.add_env("vox", vb)
            p.extra["trade_from"] = T0
            return bd, G0, G1
        if tech == "blend":
            # A short blend has no time for a slow entry: B was inaudible (30 dB under A) for half
            # of a 2-bar blend, then took over at once. It comes up in the first third with its mids
            # open enough to be heard, and A, thinned and without bass, leaves over the beat after
            # B's drop instead of being gone just before it.
            short = L <= 4
            beat_g = span / (4 * L)
            if p.extra.get("bass") == "out":
                from .newmoves import attach_bass_out, attach_touch
                attach_bass_out(A, bd, G0, G1, beat_g, clash=p.key_distance >= 3)
                attach_touch(A, bd, p, G0, G1, beat_g)
                p.extra["t_bass_swap"] = G0
                a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else G0
                b_from = max(a_end_g + 0.1, G0)
                if p.b_vox_on is not None:
                    b_from = max(b_from, _vox_floor(bd, b, p))
                _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=not p.extra.get("breath"), at=voice_at(a_end_g, b_from))
                return bd, G0, G1
            bd.add_env("gain", _power_curve(G0, G0 + (0.3 if short else 0.5) * span, rising=True))
            bd.add_env("low", [(tm - hb, 0.0), (tm + hb, 1.0)])
            bd.add_env("mid", [(G0, 0.6 if short else 0.3), (tm, 1.0)])
            bd.add_env("high", [(G0, 0.7 if short else 0.5), (tm, 1.0)])
            A.add_env("low", [(tm - hb, 1.0), (tm + hb, 0.0)])
            if late:
                A.add_env("mid", [(G0 + 0.5 * span, 1.0), (G1, 0.7)])
            else:
                A.add_env("mid", [(tm, 1.0), (G1 - 0.1 * span, 0.5 if short else 0.35)])
                A.add_env("high", [(tm + 0.1 * span, 1.0), (G1, 0.45 if short else 0.3)])
            if short or late:
                # A holds to the bar line: B's last beat before its drop is often a gap.
                A.add_env("gain", _power_curve(G1 - 0.5 * beat_g, G1 + beat_g, rising=False))
                A.in_end = float(A.to_track(G1 + beat_g)) + 0.01
            else:
                A.add_env("gain", _power_curve(G1 - 0.5 * span, G1, rising=False))
        elif tech == "bass_swap":
            # A phrase-long blend, the way house DJs ride two records: B comes in under A with no
            # bass and a soft top, the low EQ swaps at the selected bar, then A's mids
            # and highs bow out over the second half while B opens up. Neither volume ever jumps.
            bd.add_env("gain", _power_curve(G0, G0 + 0.25 * span, rising=True))
            bd.add_env("low", [(tm - hb, 0.0), (tm + hb, 1.0)])
            bd.add_env("mid", [(G0, 0.55), (tm, 0.85), (G1, 1.0)])
            bd.add_env("high", [(G0, 0.45), (tm, 0.8), (G1, 1.0)])
            A.add_env("low", [(tm - hb, 1.0), (tm + hb, 0.0)])
            A.add_env("mid", [(tm, 1.0), (G1, 0.4)])
            A.add_env("high", [(tm, 1.0), (G1 - 0.1 * span, 0.5)])
            A.add_env("gain", _power_curve(G1 - 0.35 * span, G1, rising=False))
        elif tech == "filter_swap":
            # B comes up without its bass while A plays on whole; low EQ swaps at the selected
            # bar, then A thins to its top end and leaves as B opens fully on the one.
            # The two stay power-complementary: thinning both at once left a hole (v8c, -34 dB).
            bd.add_env("gain", _power_curve(G0, G0 + 0.3 * span, rising=True))
            bd.add_env("low", [(tm - hb, 0.0), (tm + hb, 1.0)])
            bd.add_env("mid", [(G0, 0.8), (tm, 1.0)])
            bd.add_env("high", [(G0, 0.6), (tm, 0.85), (G1, 1.0)])
            A.add_env("low", [(tm - hb, 1.0), (tm + hb, 0.0)])
            A.add_env("mid", [(G0 + 0.5 * span, 1.0), (G1, 0.6)] if late else [(tm, 1.0), (G1, 0.45)])
            if L <= 4 or late:
                beat_g = span / (4 * L)
                A.add_env("gain", _power_curve(G1 - 0.5 * beat_g, G1 + beat_g, rising=False))
                A.in_end = float(A.to_track(G1 + beat_g)) + 0.01
            else:
                A.add_env("gain", _power_curve(G1 - 0.2 * span, G1, rising=False))
        else:
            tx = G0 + 0.3 * span
            A.add_env("inst", [(G0, 1.0), (G0 + 0.15 * span, 0.6), (tx, 0.0)])
            A.add_env("gain", [(G1 - 0.05, 1.0), (G1, 0.0)])
            bd.add_env("gain", _power_curve(G0, tx, rising=True))
            bd.add_env("low", [(tx - hb, 0.0), (tx + hb, 1.0)])
            bd.add_env("mid", [(G0, 0.4), (tx, 1.0)])
            bd.add_env("high", [(G0, 0.6), (tx, 1.0)])
        if p.extra.get("touch") and not late:
            from .newmoves import attach_touch
            attach_touch(A, bd, p, G0, G1, span / (4 * L))
        a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else G0
        b_from = max(a_end_g + 0.1, G0 - 1.5 * 60 / b.bpm)
        if p.b_vox_on is not None:
            b_from = max(b_from, _vox_floor(bd, b, p))
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=not p.extra.get("breath"), at=voice_at(a_end_g, b_from))
        return bd, G0, G1

    # Loops and echo: A stops on bar s.
    s, d = p.a_start_bar, p.b_start_bar
    t_L = float(A.to_global(a.downbeats[s]))
    src1 = float(a.downbeats[s])
    bar_a = float(a.downbeats[s] - a.downbeats[s - 1])
    bar_a_g = t_L - float(A.to_global(a.downbeats[s - 1]))
    A.in_end = src1 + 0.01
    beat_b_g = 60.0 / (b.bpm * b_rate_in)

    from .djmoves import SOLO, attach_solo
    if tech in SOLO:
        return attach_solo(A, b, p, vmA, vmB, make_b, t_L, src1, bar_a_g, beat_b_g)

    if tech in ("cut", "echo_cut"):
        # A plays its phrase to the bar line and stops; B's drop lands exactly there, at full level
        # (no gap, no fade over its first hit). echo_cut: A's last beat echoes a few times under B,
        # high-passed so it never muddies B's kick. cut: a short reverb wash of A's last beat.
        beat_a_g = bar_a_g / 4
        A.add_env("gain", [(t_L - 0.005, 1.0), (t_L + TAIL, 0.0)])
        if tech == "echo_cut":
            # A keeps its bass to the cut: taking it out over the last beat left a hole before B.
            # The echo itself is high-passed, so nothing low rings over B's kick.
            A.echo = (t_L, beat_a_g, "cut")
        else:
            A.echo = (t_L, beat_a_g, "wash")
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else t_L - 2 * beat_a_g
        b_from = max(t_L - 1.5 * beat_b_g, a_end_g + 0.1)
        if p.b_vox_on is not None:
            if p.b_vox_on < drop - 0.05 and float(bd.to_global(p.b_vox_on)) > a_end_g + 0.1:
                # B's pickup leads into its drop; only its voice plays before the one.
                bd.in_start = max(0.0, p.b_vox_on - 0.05)
                bd.add_env("inst", [(t_L - 0.005, 0.0), (t_L, 1.0)])
            b_from = max(b_from, _vox_floor(bd, b, p))
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=False)
        return bd, t_L - beat_a_g, t_L + beat_a_g

    if tech == "echo_out":
        beat_a_g = bar_a_g / 4
        A.add_env("gain", [(t_L - 0.005, 1.0), (t_L + 0.01, 0.0)])
        A.add_env("low", [(t_L - 2 * beat_a_g, 1.0), (t_L, 0.0)])
        A.echo = (t_L, beat_a_g)
        t_D = t_L + 2 * beat_a_g
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_D, max(0.0, drop - PRE))
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        b_from = max(t_D - 1.5 * beat_b_g, t_L + 0.05)
        if p.b_vox_on is not None:
            if p.b_vox_on < drop - 0.05:
                # B's line starts just before its drop: its voice leads in over the echo.
                bd.in_start = max(0.0, p.b_vox_on - 0.05)
            b_from = max(b_from, _vox_floor(bd, b, p))
        bd.add_env("inst", [(t_D - 0.005, 0.0), (t_D, 1.0)])
        # A's stem plays to the cut (the echo repeats its last word); only B's voice is gated.
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=False)
        return bd, t_L, t_D

    if tech == "filter_echo":
        from .filterecho import attach as filter_echo
        return filter_echo(A, p, vmA, make_b, float(b.downbeats[d]), t_L, bar_a_g, beat_b_g)

    if tech in ("ease", "filter_out"):
        # A eases out over its last bar or two (volume down a few dB, highs and then lows closing
        # like a low-pass), its voice finishing its line; a short wash of its last beat rings on.
        # B starts on the one a little under full and eases up over a beat. Nothing overlaps on a
        # beat, so tempo and key never clash.
        beat_a_g = bar_a_g / 4
        F = p.length_bars * bar_a_g
        t0 = t_L - F
        if tech == "ease":
            # The level holds until the last two beats; only the filter takes the whole ease, and at
            # most its last two bars (a 4-bar ease that dimmed from its start left a 25 dB hole, v14).
            f0 = t_L - min(F, 2 * bar_a_g)
            # 2026-12-29: volume, lows and highs all closing by the last beat was a 7 to 9 dB sag
            # before every B. The filter tells the story; the level stays up to the bar line.
            A.add_env("gain", [(t0, 1.0), (t_L - beat_a_g, 0.95), (t_L - 0.01, 0.85), (t_L + beat_a_g, 0.0)])
            A.add_env("high", [(f0, 1.0), (t_L - beat_a_g, 0.55), (t_L, 0.4)])
            A.add_env("low", [(t_L - beat_a_g, 1.0), (t_L - 0.01, 0.8), (t_L + 0.03, 0.0)])
        else:
            # filter_out: the lows drain first (a rising high-pass), the mids thin, the highs stay.
            A.add_env("low", [(t0, 1.0), (t_L - beat_a_g, 0.45), (t_L - 0.25 * beat_a_g, 0.1), (t_L, 0.0)])
            A.add_env("mid", [(t0 + 0.5 * F, 1.0), (t_L, 0.8)])
            A.add_env("high", [(t0, 1.0), (t_L, 1.1)])
            A.add_env("gain", [(t0, 1.0), (t_L - 0.01, 1.0), (t_L + 0.5 * beat_a_g, 0.0)])
        A.in_end = src1 + (1.0 if tech == "ease" else 0.5) * bar_a / 4 + 0.01
        if tech == "ease":
            _voice_off(A, p, t_L)                                 # only its beat rings on: no new word
        A.echo = (t_L, beat_a_g, "wash")
        drop = float(b.downbeats[d])
        lead = 2 * 60.0 / b.bpm                      # B's last two beats before its first bar
        creep = (EASE_CREEP and drop - lead > 0.05 and d >= 1
                 and (p.b_vox_on is None or p.b_vox_on >= drop - 0.05)
                 and not any(ln.end > drop - lead and ln.start < drop - 0.15 for ln in (vmB.lines if vmB else []))
                 and b.bar_energy_db[d - 1] >= -14.0)
        if creep:
            # B's lead-in creeps in under A's ease, high-passed and quiet (no bass, no voice), so
            # the room hears B arriving instead of one sound switching to another.
            bd = make_b(drop, t_L, drop - lead)
            g0 = float(bd.to_global(drop - lead))
            bd.add_env("gain", [(g0, 0.0), (t_L - 0.02, 0.32), (t_L, 0.62), (t_L + 0.5 * beat_b_g, 0.85),
                                (t_L + beat_b_g, 1.0)])
            bd.add_env("low", [(t_L - 0.01, 0.0), (t_L, 1.0)])
            bd.add_env("mid", [(g0, 0.5), (t_L - 0.01, 0.6), (t_L, 1.0)])
            bd.add_env("high", [(g0, 0.9), (t_L + beat_b_g, 1.0)])
            bd.add_env("vox", [(t_L - 0.01, 0.0), (t_L, 1.0)])
            p.extra["creep"] = True
        else:
            bd = make_b(drop, t_L, max(0.0, drop - PRE))
            g_in = 0.75 if tech == "ease" else 0.88          # filter_out: B drops in nearly full
            bd.add_env("gain", [(t_L - PRE, g_in), (t_L + 0.5 * beat_b_g, max(g_in, 0.85)), (t_L + beat_b_g, 1.0)])
            bd.add_env("high", [(t_L - PRE, 0.7), (t_L + beat_b_g, 1.0)])
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else t_L - 2 * beat_a_g
        b_from = max(t_L - 1.5 * beat_b_g, a_end_g + 0.1)
        if p.b_vox_on is not None:
            if p.b_vox_on < drop - 0.05 and float(bd.to_global(p.b_vox_on)) > a_end_g + 0.1:
                bd.in_start = max(0.0, p.b_vox_on - 0.05)        # B's pickup leads into its first bar
                bd.add_env("inst", [(t_L - 0.005, 0.0), (t_L, 1.0)])
            b_from = max(b_from, _vox_floor(bd, b, p))
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=False)
        return bd, t0, t_L + beat_b_g

    if tech == "fade":
        # No beatmatch: B starts on its own grid with its drop on A's exit bar, both fade across.
        F = p.length_bars * bar_a_g
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_L, max(0.0, drop - F))
        lead = [e for e in b.bar_energy_db[max(0, d - p.length_bars):d]]
        quiet_in = drop - F < 0.5 * F or not lead or float(np.mean(lead)) < -8.0
        # Where B lands soft (an intro that only builds a bar or two later), A carries on under it,
        # beat only, and fades out by the bar where B gets loud, so the level holds.
        t_loud = t_L
        for e in range(d, min(d + 4, len(b.bar_energy_db), len(b.downbeats))):
            if b.bar_energy_db[e] >= -7.0:
                break
            if e + 1 < len(b.downbeats):
                t_loud = float(bd.to_global(b.downbeats[e + 1]))
        t_loud = min(t_loud, t_L + 3 * bar_a_g)
        from .levels import audible_span
        a_heard = min(a.duration, audible_span(a)[1])     # A's music, not its closing silence
        if t_loud > t_L + 0.5 * F + 0.05 and a_heard - src1 > (t_loud - t_L) + 0.1:
            A.in_end = float(A.to_track(t_loud)) + 0.01
            _voice_off(A, p, t_L)
            A.add_env("low", [(t_L - eps, 1.0), (t_L, 0.35), (t_loud, 0.0)])
            A.add_env("gain", [(t_L - 0.5 * F, 1.0)] + _power_curve(t_L, t_loud, rising=False))
        elif quiet_in and a_heard - src1 > 0.5 * F + 0.1:
            # B has little to play before its landing (it starts at its top or a soft intro):
            # A fades across the landing instead of before it, its beat only (its voice ends on
            # the bar line, where its line ended), so the room is never left with nothing.
            A.in_end = float(A.to_track(t_L + 0.5 * F)) + 0.01
            _voice_off(A, p, t_L)
            A.add_env("low", [(t_L - eps, 1.0), (t_L, 0.0)])
            A.add_env("gain", _power_curve(t_L - 0.5 * F, t_L + 0.5 * F, rising=False))
        elif a_heard - src1 > 1.5 * bar_a / 4 + 0.05:
            # B plays before its landing but filtered, so it fills little (its bass is out): A holds
            # full to the bar line, hands its bass over on the one, and its beat fades under B's
            # first beat and a half. Fading A before the one left up to 22 dB of dead air in 10 of
            # 18 fades, and the whole sound changed at once (2026-12-29).
            beat_a = bar_a_g / 4
            A.in_end = float(A.to_track(t_L + 1.5 * beat_a)) + 0.01
            _voice_off(A, p, t_L)
            A.add_env("low", [(t_L - eps, 1.0), (t_L + 0.03, 0.0)])
            A.add_env("gain", [(t_L - 0.25 * beat_a, 1.0)] + _power_curve(t_L, t_L + 1.5 * beat_a, rising=False))
            A.echo = (t_L, beat_a, "wash")
        elif quiet_in:
            # B has nothing to fill with and A's music ends at its exit bar: fading A out early
            # would leave a hole (night run: -40 dB). A plays on to its last beat and hands over
            # on the bar line.
            beat_a = bar_a_g / 4
            A.add_env("low", [(t_L - beat_a, 1.0), (t_L, 0.0)])
            A.add_env("gain", _power_curve(t_L - beat_a, t_L, rising=False))
        else:
            # B comes in filtered (no bass, dull top), so it fills little at first: A holds full
            # for the first half and fades over the second, its bass going out late (night run:
            # an even crossfade left -40 dB in the middle).
            A.add_env("low", [(t_L - 0.4 * F, 1.0), (t_L - 0.1 * F, 0.0)])
            A.add_env("gain", [(t_L - F, 1.0)] + _power_curve(t_L - 0.3 * F, t_L, rising=False))
        bd.add_env("gain", _power_curve(t_L - F, t_L, rising=True))
        bd.add_env("low", [(t_L - eps, 0.0), (t_L, 1.0)])
        # A is gone at t_L, so a line it would sing later never holds B's voice back: the fallback
        # fade carried the end of A's whole song, and B played 20 s with no voice (2026-12-24).
        a_end = p.a_vox_end if p.a_vox_end is None or float(A.to_global(p.a_vox_end)) <= t_L else None
        a_end_g = float(A.to_global(a_end)) if a_end is not None else t_L - F
        b_from = max(a_end_g + 0.1, t_L - F)
        if p.a_vox_end is not None and a_end is None:
            b_from = max(b_from, t_L - 0.02)            # A may sing right up to its exit bar
        if p.b_vox_on is not None:
            b_from = max(b_from, _vox_floor(bd, b, p))
        _hand_voice(A, bd, vmA, vmB, a_end, b_from)
        return bd, t_L - F, t_L

    if tech in ("spinback", "brake"):
        beat_a_g = bar_a_g / 4
        # The hand comes in: A dips a little over its last beat, the record is thrown back (or
        # braked) with A's last beat echoing under it and a reverb wash, and B fades up on the drop.
        A.add_env("gain", [(t_L - beat_a_g, 1.0), (t_L - 0.005, 0.8), (t_L + 0.005, 0.0)])
        A.echo = (t_L, beat_a_g)
        t_D = t_L + 2 * beat_a_g
        A.platters.append(Platter(tech, t_L, (1.6 if tech == "spinback" else 2.0) * beat_a_g, src1, "full",
                                  beat_a_g, gain=0.8))
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_D, max(0.0, drop - PRE))
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        bd.add_env("gain", [(t_D - 0.03, 0.0), (t_D + 0.02, 0.55), (t_D + beat_a_g, 1.0)])
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, t_D - 0.02, fade_a=False)
        return bd, t_L, t_D

    if tech == "scratch_in":
        beat_a_g = bar_a_g / 4
        t_S = t_L - bar_a_g
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        bd.platters.append(Platter("scratch", t_S, bar_a_g, p.extra["stab"] - 0.02, "vox", beat_a_g,
                                   amp=min(0.25, 0.5 * beat_a_g), gain=0.9))
        _fade_a_before(A, vmA, p.a_vox_end, t_S)
        A.add_env("gain", [(t_L - 0.005, 1.0), (t_L + 0.005, 0.0)])
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, t_L - 0.02, fade_a=False)
        return bd, t_S, t_L

    if tech == "bend":
        # A's instrumental loops the beats before its exit bar; the loop's speed moves smoothly
        # from A's current rate until one pass lasts exactly B's bars, and B drops as it ends.
        q, k, passes = p.extra["beats"], p.extra["b_bars"], p.extra["passes"]
        j = a.bar_beat_index(s)
        src0 = float(a.beats[j - q])
        span = src1 - src0
        v0 = span / (t_L - float(A.to_global(src0)))
        v1 = span / (k * _bar_len(b, d) / b_rate_in)
        sp = np.linspace(v0, v1, passes + 1)
        # Speed is linear in source position, so a pass from speed x to y lasts span*ln(y/x)/(y-x).
        pattern = [span * (math.log(y / x) / (y - x) if abs(y - x) > 1e-9 else 1.0 / x) for x, y in zip(sp, sp[1:])]
        loop = Loop(src0, src1, p.extra.get("stems", "inst"), t_L, pattern, pattern[0], bend=(v0, v1))
        t_D = loop.end
        loop.hp = [(t_D - 2 * pattern[-1], 0.0), (t_D, 0.6)]
        A.loops.append(loop)
        A.add_env("gain", [(t_L - eps, 1.0), (t_L + TAIL, 0.0)])
        _fade_a_before(A, vmA, p.a_vox_end, t_L)
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_D, max(0.0, drop - PRE))
        b_from = max(t_D - 1.5 * beat_b_g, t_L + 0.05)
        # By the last bar of the slowdown the loop runs at B's tempo: B's bar before its drop
        # slides in under it (no bass, fading up), so the handover is a blend, not a jump.
        from .levels import inst_bars, quiet
        lb = inst_bars(b)
        if (d >= 1 and k >= 1 and pattern[-1] >= 0.9 * _bar_len(b, d) / b_rate_in
                and not quiet(lb, [d - 1], -12.0)
                and (p.b_vox_on is None or p.b_vox_on >= drop - 0.05)):
            t_in = float(bd.to_global(b.downbeats[d - 1]))
            bd.in_start = float(b.downbeats[d - 1])
            bd.add_env("gain", [(t_in, 0.0), (t_in + 0.5 * (t_D - t_in), 0.55), (t_D - eps, 0.8), (t_D, 1.0)])
            bd.add_env("low", [(t_D - eps, 0.0), (t_D, 1.0)])
            bd.add_env("high", [(t_in, 0.5), (t_D, 1.0)])
            bd.add_env("vox", [(t_in, 0.0)])          # only B's beat slides in; its voice waits
            b_from = max(b_from, t_D)
            p.extra["slide"] = True
            p.reasons.append("B's last bar before its drop slides in under the slowed loop, bass on the drop")
        if p.b_vox_on is not None:
            if p.b_vox_on < drop - 0.05:
                bd.in_start = max(0.0, p.b_vox_on - 0.05)    # B's pickup leads into the drop
                bd.add_env("inst", [(t_D - 0.005, 0.0), (t_D, 1.0)])
            b_from = max(b_from, _vox_floor(bd, b, p))
        if loop.stems == "full":
            b_from = max(b_from, t_D + 0.02)          # A's looped voice has the floor until the drop
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=False)
        return bd, t_L, t_D

    if tech == "acapella_drop":
        # The beat drops out for A's last bar (a reverb wash of it rings on), A's voice sings its
        # line alone over a rising sweep, and B lands on the one at full level.
        # The break is a bar, or half a bar on a slow song (a whole slow bar without bass sagged,
        # v13). The beat thins out rather than vanishing: bass gone, the rest down to a whisper.
        t_cut = t_L - (bar_a_g if bar_a_g <= 2.0 else bar_a_g / 2)
        A.add_env("inst", [(t_cut - 0.01, 1.0), (t_cut + 0.06, 0.3)])
        A.add_env("low", [(t_cut - 0.01, 1.0), (t_cut + 0.06, 0.0)])
        A.add_env("mid", [(t_cut - 0.01, 1.0), (t_cut + 0.06, 0.6)])
        a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else t_L
        t_e = max(t_L, a_end_g + 0.05)
        A.in_end = float(A.to_track(t_e + 0.2)) + 0.01
        A.add_env("gain", [(t_e, 1.0), (t_e + 0.15, 0.0)])
        lvl = SMOOTH.get(p.extra.get("mood", "normal"), SMOOTH["normal"])["riser"] or 0.05
        A.platters.append(Platter("riser", t_cut, t_L - t_cut, _root_hz(A.ta), gain=lvl))
        p.extra["riser"] = True
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_L, max(0.0, drop - PRE))
        b_from = max(t_L + 0.02, a_end_g + 0.1)
        if p.b_vox_on is not None:
            b_from = max(b_from, _vox_floor(bd, b, p))
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, b_from, fade_a=False)
        return bd, t_cut, t_L

    if tech == "roll_drop":
        # A's last bar loops and rolls ever shorter under a rising high-pass, on its own tempo;
        # B's drop slams in at full level the moment the roll ends. The beats never overlap.
        A.add_env("gain", [(t_L - eps, 1.0), (t_L + TAIL, 0.0)])
        Ua = bar_a_g
        # The fast end of the roll runs at B's tempo (its bar, or a half or double of it, when that
        # is within 15% of A's), so the roll's rhythm is already B's when B lands.
        Ub = min((4 * beat_b_g * k for k in (0.5, 1.0, 2.0)), key=lambda u: abs(math.log(u / Ua)))
        Ub = Ub if abs(math.log(Ub / Ua)) <= math.log(1.15) else Ua
        t = t_L
        if p.length_bars == 2:
            # One whole bar first. Its old pattern (half, half, quarter, quarter) was 1.5 bars, so a
            # "2 bar" roll ran 2.5 and B's drop landed half a bar off ("olcu kacmis, 1 bar degil",
            # five times in the 2026-12-18 hip hop set). Then it was one whole bar and straight into
            # quarters: "the roll is not smooth enough" (2026-12-31). Now every step halves: two
            # halves, two quarters, four eighths, two bars in all.
            head = Loop(src1 - bar_a, src1, "full", t, [Ua / 2] * 2, Ua)
            head.fade_in = ROLL_LOOP_FADE      # "even 0.1 s would save that high volume" (2026-12-18)
            head.hp = [(t, 0.0), (head.end, 0.3)]
            A.loops.append(head)
            t = head.end
        loop = Loop(src1 - bar_a, src1, "full", t, [Ub / 4] * 2 + [Ub / 8] * 4 if p.length_bars == 2 else
                    [Ub / 2, Ub / 4, Ub / 8, Ub / 8], Ub)
        if p.length_bars != 2:
            loop.fade_in = ROLL_LOOP_FADE
        loop.hp = [(t, 0.3 if p.length_bars == 2 else 0.0), (loop.end, 0.7)]
        A.loops.append(loop)
        t_D = loop.end
        drop = float(b.downbeats[d])
        # B's bar before its drop rises in under the roll's last bar, its bass held and its voice
        # still waiting (_open_voice), so the drop arrives out of something ("fade in can be
        # added like just a bit on the loops", 2026-12-18).
        fade_in = ROLL_FADE_IN > 0 and d >= 1
        bd = make_b(drop, t_D, float(b.downbeats[d - 1]) if fade_in else max(0.0, drop - PRE))
        bd.add_env("low", [(t_D - eps, 0.0), (t_D, 1.0)])
        if fade_in:
            t0 = max(loop.start, float(bd.to_global(b.downbeats[d - 1])))
            bd.add_env("gain", [(t0, 0.0), (t_D - eps, ROLL_FADE_IN), (t_D, 1.0)])
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, t_D + 0.02, fade_a=False)
        return bd, t_L, t_D

    bar_b_g = 4 * beat_b_g
    m = p.extra["m"]
    U = bar_b_g * m
    if tech == "lyric_loop" and p.extra.get("under") == "a":
        U = bar_a_g                      # nothing of B plays under it: A's own bar
    A.add_env("gain", [(t_L - eps, 1.0), (t_L + TAIL, 0.0)])

    if tech == "loop_roll":
        if p.flavor == "stutter":
            h = U / 2
            pattern = [h] * 4 + [h / 2] * 4 + [h / 4] * 8
            loop = Loop(src1 - bar_a / 2, src1, "full", t_L, pattern, h)
        else:
            pattern = [U, U, U / 2, U / 2, U / 4, U / 4] + [U / 8] * 4
            loop = Loop(src1 - bar_a, src1, "inst", t_L, pattern, U)
            _fade_a_before(A, vmA, p.a_vox_end, t_L)
        t_D = t_L + 4 * U
        loop.hp = [(t_L + 2 * U, 0.0), (t_D, 0.9)]
        A.loops.append(loop)
        drop = float(b.downbeats[d])
        bd = make_b(drop, t_D, 0.0)
        bd.in_start = max(0.0, float(bd.to_track(t_L)))
        bd.add_env("gain", [(t_L, 0.0), (t_L + 2 * U, 0.7), (t_D - eps, 0.75), (t_D, 1.0)])
        bd.add_env("low", [(t_D - eps, 0.0), (t_D, 1.0)])
        bd.add_env("mid", [(t_L, 0.4), (t_D - eps, 0.6), (t_D, 1.0)])
        bd.add_env("high", [(t_L, 0.6), (t_D, 1.0)])
        earliest = t_D + 0.02 if p.flavor == "stutter" else max(t_D - 1.5 * beat_b_g, t_L + 0.05)
        if p.b_vox_on is not None:
            earliest = max(earliest, _vox_floor(bd, b, p))
        _open_voice(bd, vmB, earliest)
        return bd, t_L, t_D

    if tech == "vocal_over_loop":
        n = p.length_bars
        v0 = d - n
        bd = make_b(float(b.downbeats[v0]), t_L, 0.0)
        t_D = float(bd.to_global(b.downbeats[d]))
        count = max(2, int(round((t_D - t_L) / U)))
        pattern = [U] * (count - 1) + [U / 2, U / 2]
        pattern[-1] += (t_D - t_L) - sum(pattern)
        loop = Loop(src1 - bar_a, src1, "inst", t_L, pattern, U)
        loop.hp = [(t_D - U / 2, 0.0), (t_D, 0.6)]
        # The beat steps back a little as B's voice comes in: he heard the loop, not the singer.
        t_v = max(t_L, float(bd.to_global(p.b_vox_on)))
        loop.level = [(t_v, 1.0), (min(t_v + U / 2, t_D), VOICE_OVER)]
        A.loops.append(loop)
        bd.in_start = max(0.0, min(float(b.downbeats[v0]), p.b_vox_on - 0.3))
        bd.add_env("inst", [(t_D - eps, 0.0), (t_D, 1.0)])
        a_end_g = float(A.to_global(p.a_vox_end)) if p.a_vox_end is not None else t_L - 1.0
        _hand_voice(A, bd, vmA, vmB, p.a_vox_end, max(a_end_g + 0.1, float(bd.to_global(p.b_vox_on)) - 0.01))
        return bd, t_L, t_D

    if tech == "lyric_loop":
        n = p.length_bars
        t_D = t_L + n * U                     # B's drop: the scratch ends and B is full here
        line = (src1 - bar_a, src1)
        seam = p.extra.get("seam", line[0])
        dl = seam - line[0]                   # <= 0: the sung loop starts on a pickup before the bar
        t_V = float(A.to_global(seam + bar_a))
        pat = [x * U for x in p.extra["pat"]]
        vox = Loop(seam, seam + bar_a, "vox", t_V, pat, U)
        vox.hp = [(t_D - U, 0.0), (t_D - U / 2, 0.35)]
        A.loops.append(vox)
        if dl < -1e-3:
            A.add_env("vox", [(t_V - eps, 1.0), (t_V, 0.0)])   # A's own voice gives way to the loop
        # The line is scratched from the loop's end to B's drop (about two beats), ending on the one.
        A.platters.append(Platter("scratch", vox.end, t_D - vox.end, p.extra["stab"] - 0.02, "vox", U / 4,
                                  amp=min(0.25, U / 8), gain=0.9, style="chirp"))
        drop = float(b.downbeats[d])
        if p.extra.get("under") == "b":
            # B's lead-in builds under the loop: bass half down, mids opening; all full on the one.
            bd = make_b(drop, t_D, float(b.downbeats[d - n]))
            bd.add_env("low", [(t_L, 0.45), (t_D - eps, 0.6), (t_D, 1.0)])
            bd.add_env("mid", [(t_L, 0.7), (t_D - eps, 0.9), (t_D, 1.0)])
            bd.add_env("gain", [(t_L, 0.85), (t_D - eps, 0.95), (t_D, 1.0)])
        else:
            # A's own beat keeps the groove under its voice, rolls with it and closes its filter.
            beat = Loop(line[0], line[1], "inst", t_L, [U] * (n - 1) + [U / 2, U / 4, U / 8, U / 8], U)
            beat.hp = [(t_L, 0.0), (t_D, 0.75)]
            A.loops.append(beat)
            bd = make_b(drop, t_D, max(0.0, drop - PRE))
            bd.add_env("low", [(t_D - eps, 0.0), (t_D, 1.0)])
        _hand_voice(A, bd, vmA, vmB, None, t_D, fade_a=False)
        return bd, t_L, t_D

    raise ValueError(tech)
