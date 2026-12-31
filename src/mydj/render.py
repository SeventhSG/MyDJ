"""Render a planned mix to audio.

Model: every track is a deck placed on one global timeline. A deck has
  - a warp map (anchors from its own time to global time), so the incoming track can
    be locked beat by beat onto the outgoing track's grid and then eased back to
    its own tempo,
  - automation for overall gain and a 3-band DJ EQ (low, mid, high),
  - an optional echo-out tail.
Decks are rendered one at a time and summed, then a look-ahead limiter protects the master.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import pedalboard
from numba import njit
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import butter, sosfilt, sosfiltfilt

from . import audio, scratch
from .analysis import TrackAnalysis
from .planner import TransitionPlan, plan_transition

SR = audio.SR
TARGET_LUFS = -14.0
RAMP_BEATS = 32          # after a blend, ease B back to its own tempo over 8 bars
LOW_XOVER = 200.0        # DJ mixer style EQ split points (Hz)
HIGH_XOVER = 2500.0

_LP_LOW = butter(4, LOW_XOVER, "low", fs=SR, output="sos")
_LP_HIGH = butter(4, HIGH_XOVER, "low", fs=SR, output="sos")


def _smoothstep(u: float) -> float:
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


@dataclass
class Loop:
    """A short piece of a deck's own audio repeated on the timeline (a DJ loop or roll).
    The source is retimed once so one pass lasts `unit` global seconds; each pattern entry
    plays the start of that pass for its length, so shorter entries make a roll."""
    src0: float                      # source span, track seconds
    src1: float
    stems: str                       # "inst" (beat only) or "full" (beat and voice)
    start: float                     # global seconds
    pattern: list[float]             # global seconds per repetition
    unit: float                      # global length of one full pass
    hp: list[tuple[float, float]] = field(default_factory=list)   # (global t, high-pass mix 0..1)
    # Tempo bend: playback speed (source seconds per global second) at the loop's start and
    # end. The passes play back to back and the speed moves smoothly between the two, so
    # each pattern entry is one pass at the speed it has there.
    bend: tuple[float, float] | None = None
    # (seconds, starting level): the loop rises from that level over its first seconds, where
    # the outgoing deck's own tail still rings (two downbeats at once read as a volume jump).
    fade_in: tuple[float, float] | None = None
    seam: float | None = None        # set when rendered: how alike the loop's two seams are (0..1)
    # Release: the loop does not stop dead when its pattern ends. Its last half pass rings on as
    # a reverb wash at this level (0 = off), high-passed so the next song's kick stays clean.
    tail: float = 0.0
    level: list[tuple[float, float]] = field(default_factory=list)   # (global t, volume): under a voice

    @property
    def end(self) -> float:
        return self.start + sum(self.pattern)


@dataclass
class Platter:
    """The record moved by hand. Plays the deck's own audio along a position curve (track
    seconds against global time), so speed and pitch move together, like vinyl.
      scratch   the sound at `src` scratched in time by hand and crossfader (scratch.py).
      spinback  the record is grabbed and thrown backwards, slowing to a stop.
      brake     the turntable is stopped: the record winds down to nothing."""
    kind: str
    start: float          # global seconds
    dur: float            # global seconds
    src: float            # track position under the needle at start
    stems: str = "full"   # "full", "vox" or "inst"
    beat: float = 0.5     # global beat length, for scratch strokes
    amp: float = 0.25     # about how much of the sound a scratch stroke covers, track seconds
    gain: float = 1.0
    style: str = "baby"   # scratch only: "baby", "chirp" or "cut" (see scratch.py)

    @property
    def end(self) -> float:
        return self.start + self.dur


@dataclass
class Deck:
    ta: TrackAnalysis
    in_start: float
    in_end: float
    offset: float = 0.0                                  # used when there are no anchors
    anchors: list[tuple[float, float]] = field(default_factory=list)  # (track time, global time)
    # gain: whole deck. low/mid/high: DJ EQ on the instrumental. vox / inst: stem faders.
    # rest: everything on the instrumental except the drums (0 = drums only).
    env: dict[str, list[tuple[float, float]]] = field(
        default_factory=lambda: {"gain": [], "low": [], "mid": [], "high": [], "vox": [], "inst": [], "rest": []})
    echo: tuple[float, float] | None = None              # (global cut time, beat length)
    use_stems: bool = False
    loops: list[Loop] = field(default_factory=list)
    platters: list[Platter] = field(default_factory=list)

    @property
    def t_last(self) -> float:
        return max([self.g_end] + [lp.end for lp in self.loops] + [pl.end for pl in self.platters])

    @property
    def track_path(self) -> str:
        return self.ta.path

    def to_track(self, t_global):
        """Inverse of to_global: global time to this track's own time."""
        t = np.asarray(t_global, dtype=float)
        if len(self.anchors) < 2:
            return t - self.offset
        ain = np.array([a for a, _ in self.anchors])
        aout = np.array([b for _, b in self.anchors])
        res = np.interp(t, aout, ain)
        res = np.where(t < aout[0], ain[0] + (t - aout[0]), res)
        return np.where(t > aout[-1], ain[-1] + (t - aout[-1]), res)

    def to_global(self, t):
        t = np.asarray(t, dtype=float)
        if len(self.anchors) < 2:
            return t + self.offset
        ain = np.array([a for a, _ in self.anchors])
        aout = np.array([b for _, b in self.anchors])
        res = np.interp(t, ain, aout)
        res = np.where(t < ain[0], aout[0] + (t - ain[0]), res)
        return np.where(t > ain[-1], aout[-1] + (t - ain[-1]), res)

    @property
    def g_start(self) -> float:
        return float(self.to_global(self.in_start))

    @property
    def g_end(self) -> float:
        return float(self.to_global(self.in_end))

    def add_env(self, name: str, points: list[tuple[float, float]]) -> None:
        self.env[name].extend(points)
        self.env[name].sort()


@dataclass
class Transition:
    a: int
    b: int
    plan: TransitionPlan
    t_start: float    # global seconds
    t_end: float


@dataclass
class Mix:
    decks: list[Deck]
    transitions: list[Transition]

    @property
    def duration(self) -> float:
        return max(d.t_last for d in self.decks) + 8.0


# --------------------------------------------------------------------------- planning onto the timeline

def build_mix(tracks: list[TrackAnalysis], stems: bool = False, mood: str = "normal",
              reorder: bool = False) -> Mix:
    """Plan every transition onto one timeline. With stems, planning is vocal-aware, and with
    reorder the running order is chosen from how well each pair actually mixes."""
    ctx = None
    if stems:
        from .livemix import build_live_mix, plan_order
        from .planner_vocal import load_context

        ctx = [load_context(t) for t in tracks]
        if reorder:
            order = plan_order(tracks, ctx, mood)
            tracks, ctx = [tracks[i] for i in order], [ctx[i] for i in order]
        return build_live_mix(tracks, ctx, mood)
    first = tracks[0]
    decks = [Deck(first, in_start=0.0, in_end=first.duration, offset=0.0, use_stems=stems)]
    transitions: list[Transition] = []
    history: list[TransitionPlan] = []
    for i, b in enumerate(tracks[1:], 1):
        a_deck = decks[-1]
        if ctx:
            from .tricks import attach_trick, deck_rate, plan_trick

            p = plan_trick(ctx[i - 1], ctx[i], history, deck_rate(a_deck))
            if p is not None:
                b_deck, t0, t1 = attach_trick(a_deck, b, p)
                b_deck.use_stems = stems
                history.append(p)
                transitions.append(Transition(len(decks) - 1, len(decks), p, t0, t1))
                decks.append(b_deck)
                continue
        if ctx:
            from .planner_vocal import plan_vocal_transition

            from .planner_vocal import plan_vocal_transition_v1

            p = plan_vocal_transition_v1(ctx[i - 1], ctx[i])
        else:
            p = plan_transition(a_deck.ta, b)
        if p.technique == "echo_out":
            p.flavor = _pick_flavor(p, a_deck, b, transitions[-1].plan if transitions else None)
        b_deck = _attach(a_deck, b, p)
        b_deck.use_stems = stems
        history.append(p)
        transitions.append(Transition(len(decks) - 1, len(decks), p, *_window(a_deck, p)))
        decks.append(b_deck)
    return Mix(decks, transitions)


def _pick_flavor(p: TransitionPlan, a_deck: Deck, b: TrackAnalysis, prev: TransitionPlan | None) -> str:
    """Choose how to cross a tempo gap, and do not repeat the previous move if another fits.
    slam: B starts loud (its hook, or a full first bar) and its pickup does not run into A's voice.
    echo: best when A just finished a phrase, so the echo repeats its last word.
    filter: always possible."""
    a = a_deck.ta
    beat = 60.0 / a.bpm
    entry = p.b_start_bar
    b_loud = entry < len(b.bar_energy_db) and b.bar_energy_db[entry] >= -4.0
    lead = (b.downbeats[entry] - p.b_vox_on) if p.b_vox_on is not None and p.b_vox_on < b.downbeats[entry] else 0.0
    a_voice_end = p.a_vox_end if p.a_vox_end is not None else a.downbeats[p.a_start_bar] - 2 * beat
    slam_ok = (p.entry_label == "hook" or b_loud) and a.downbeats[p.a_start_bar] - lead >= a_voice_end + 0.05
    options = (["slam"] if slam_ok else []) + (["echo", "filter"] if p.a_vox_end is not None else ["filter", "echo"])
    prev_move = (prev.flavor or prev.technique) if prev is not None else None
    for o in options:
        if o != prev_move:
            return o
    return options[0]


def _window(a_deck: Deck, p: TransitionPlan) -> tuple[float, float]:
    a = a_deck.ta
    t0 = float(a_deck.to_global(a.downbeats[p.a_start_bar]))
    end_bar = min(p.a_start_bar + max(p.length_bars, 1), a.n_bars)
    return t0, float(a_deck.to_global(a.downbeats[end_bar]))


def _attach(a_deck: Deck, b: TrackAnalysis, p: TransitionPlan) -> Deck:
    a = a_deck.ta
    s, L = p.a_start_bar, p.length_bars
    if p.technique == "echo_out":
        return _attach_echo_out(a_deck, b, s, p)
    if p.technique == "glide_blend":
        return _attach_glide(a_deck, b, p)

    t_s = float(a_deck.to_global(a.downbeats[s]))
    t_e = float(a_deck.to_global(a.downbeats[s + L]))
    bar = (t_e - t_s) / L
    a_deck.in_end = a.downbeats[s + L] + 0.01

    # Lock B's beats onto A's beats (with half/double time support).
    ai0 = a.bar_beat_index(s)
    bj0 = b.bar_beat_index(p.b_start_bar)
    n_a_beats = L * 4
    r = p.tempo_ratio
    anchors: list[tuple[float, float]] = []
    k = 0
    while bj0 + k < len(b.beats):
        a_idx = ai0 + k * r
        if a_idx > ai0 + n_a_beats or a_idx >= len(a.beats):
            break
        if float(a_idx).is_integer():
            anchors.append((b.beats[bj0 + k], float(a_deck.to_global(a.beats[int(a_idx)]))))
        k += 1
    if len(anchors) < 2:
        return _attach_echo_out(a_deck, b, s, p)

    # Then ease back to B's own tempo, beat by beat.
    last_j = bj0 + k - 1
    while b.beats[last_j] != anchors[-1][0]:
        last_j -= 1
    f0 = (anchors[-1][0] - anchors[-2][0]) / (anchors[-1][1] - anchors[-2][1])
    out_t = anchors[-1][1]
    for q in range(1, RAMP_BEATS + 1):
        j = last_j + q
        if j >= len(b.beats):
            break
        din = b.beats[j] - b.beats[j - 1]
        f = f0 + (1.0 - f0) * _smoothstep(q / RAMP_BEATS)
        out_t += din / f
        anchors.append((b.beats[j], out_t))

    bd = Deck(b, in_start=b.beats[bj0], in_end=b.duration, anchors=anchors)
    eps = 0.012
    if p.technique == "blend":
        t_m = float(a_deck.to_global(a.downbeats[s + L // 2]))
        # Outgoing: bass out on the swap downbeat, mids then highs fade, fader last.
        a_deck.add_env("low", [(t_m - eps, 1.0), (t_m + eps, 0.0)])
        a_deck.add_env("mid", [(t_m, 1.0), (t_e - bar * L / 8, 0.3)])
        a_deck.add_env("high", [(t_m + bar * L / 8, 1.0), (t_e, 0.3)])
        a_deck.add_env("gain", [(t_e - bar * L / 4, 1.0), (t_e - bar * L / 8, 0.7), (t_e, 0.0)])
        # Incoming: fader up early with bass killed, mids and highs rise, bass in on the swap.
        bd.add_env("gain", [(t_s, 0.0), (t_s + bar * L / 8, 0.75), (t_s + bar * L / 4, 1.0)])
        bd.add_env("low", [(t_m - eps, 0.0), (t_m + eps, 1.0)])
        bd.add_env("mid", [(t_s, 0.25), (t_m, 1.0)])
        bd.add_env("high", [(t_s, 0.5), (t_m, 1.0)])
        # Vocals bypass the EQ, so give them the same shape the mid band has.
        a_deck.add_env("vox", list(a_deck.env["mid"][-2:]) + [(t_e, 0.0)])
        bd.add_env("vox", [(t_s, 0.25), (t_m, 1.0)])
    elif p.technique == "beat_under":
        a_deck.in_end = a.downbeats[s + L] + 1.5
        b_on = float(bd.to_global(p.b_vox_on)) if p.b_vox_on is not None else t_e - 0.03
        # No clamp to the swap: a phrase starting just after the downbeat must not be let in early.
        # A's vocal fades just after its last line, always before B's first word.
        f0 = float(a_deck.to_global(p.a_vox_end)) if p.a_vox_end is not None else t_s
        f1 = min(f0 + p.a_vox_fade, b_on - 0.01)
        f0 = min(f0, f1 - 0.01)
        a_deck.add_env("vox", [(f0, 1.0), (f1, 0.0)])
        if p.acapella:
            # A's beat drops out halfway, leaving A's vocal over B's beat; B's bass takes over then.
            t_h = t_s + bar * max(L / 2, 1)
            a_deck.add_env("inst", [(t_s, 1.0), (t_h, 0.0)])
            bd.add_env("low", [(t_h - eps, 0.0), (t_h + eps, 1.0)])
        else:
            a_deck.add_env("low", [(t_e - eps, 1.0), (t_e + eps, 0.0)])
            a_deck.add_env("mid", [(t_s + bar * L / 2, 1.0), (t_e, 0.3)])
            a_deck.add_env("inst", [(t_e - eps, 1.0), (t_e + 0.01, 0.0)])
            bd.add_env("low", [(t_e - eps, 0.0), (t_e + eps, 1.0)])
        a_deck.add_env("gain", [(t_e + 0.8, 1.0), (t_e + 1.4, 0.0)])
        bd.add_env("gain", [(t_s, 0.0), (t_s + bar * max(L / 4, 0.5), 1.0)])
        bd.add_env("vox", [(b_on - 0.02, 0.0), (b_on, 1.0)])
        bd.add_env("mid", [(t_s, 0.85 if p.acapella else 0.5), (t_e, 1.0)])
        bd.add_env("high", [(t_s, 1.0 if p.acapella else 0.7), (t_e, 1.0)])
    else:  # drop_swap: short layer, then a hard swap on the downbeat
        # If A is already winding down, B must carry the energy or the room goes quiet.
        a_quiet = float(np.mean(a.bar_energy_db[s:s + L])) < -8.0 if L else False
        mid0, mid1, high0 = (0.6, 0.8, 0.8) if a_quiet else (0.2, 0.45, 0.4)
        a_deck.add_env("high", [(t_s, 1.0), (t_e, 0.6)])
        a_deck.add_env("gain", [(t_e - eps, 1.0), (t_e + 0.004, 0.0)])
        bd.add_env("gain", [(t_s, 0.0), (t_s + (bar if a_quiet else 2 * bar), 1.0)])
        a_bass_gone = float(np.mean(a.bar_bass_db[s:s + L])) < -10.0 if L else False
        if a_quiet and a_bass_gone:
            # A's low end has already left, so there is no bass clash to avoid: let B's
            # bass (often most of a rap track's energy) in early, and clear A's out.
            a_deck.add_env("low", [(t_s, 1.0), (t_s + bar, 0.0)])
            bd.add_env("low", [(t_s, 0.0), (t_s + bar, 0.8), (t_e - eps, 0.8), (t_e + 0.004, 1.0)])
        else:
            bd.add_env("low", [(t_e - eps, 0.0), (t_e + 0.004, 1.0)])
        bd.add_env("mid", [(t_s, mid0), (t_e - eps, mid1), (t_e + 0.004, 1.0)])
        bd.add_env("high", [(t_s, high0), (t_e - eps, 1.0)])
        bd.add_env("vox", [(t_s, mid0), (t_e - eps, mid1), (t_e + 0.004, 1.0)])
    return bd


def _attach_glide(a_deck: Deck, b: TrackAnalysis, p: TransitionPlan) -> Deck:
    """Both decks on one beat grid whose tempo glides from A's to B's across the blend."""
    a = a_deck.ta
    a0, L, r = p.a_start_bar, p.length_bars, p.tempo_ratio
    ai0 = a.bar_beat_index(a0)
    N = L * 4                                   # beats of the shared grid (A's counting)
    bj0 = b.bar_beat_index(p.b_start_bar)
    b_beat = float(np.median(np.diff(b.beats[bj0:bj0 + 16])))
    target = b_beat * r                         # grid beat length once we are at B's tempo
    # Build the gliding grid from A's actual beats toward B's tempo. In a mashup the tempo
    # holds at A's while A's vocal rides over B's beat, so the voice is never stretched.
    k_off = 0
    if p.acapella and p.a_vox_end is not None:
        k_off = int(np.searchsorted(a.beats[ai0:ai0 + N + 1], p.a_vox_end))
        k_off = min(k_off, N - 4)
    G = [float(a_deck.to_global(a.beats[ai0]))]
    for k in range(1, N + 1):
        w = _smoothstep((k - k_off) / (N - k_off)) if k > k_off else 0.0
        d_a = a.beats[ai0 + k] - a.beats[ai0 + k - 1]
        G.append(G[-1] + (1 - w) * d_a + w * target)
    # A follows the grid (it speeds up or slows down toward B's tempo, then leaves).
    a_deck.anchors = sorted(set(a_deck.anchors) | {(a.beats[ai0], G[0])} if a_deck.anchors else
                            {(a.beats[ai0] - 1.0, G[0] - 1.0), (a.beats[ai0], G[0])})
    for k in range(1, N + 1):
        a_deck.anchors.append((a.beats[ai0 + k], G[k]))
    a_deck.anchors.sort()
    a_deck.in_end = a.beats[ai0 + N] + 0.01
    # B's beats sit on the same grid (one B beat spans r grid beats).
    anchors = []
    j = 0
    while bj0 + j < len(b.beats):
        k = j * r
        if k > N:
            break
        if float(k).is_integer():
            anchors.append((b.beats[bj0 + j], G[int(k)]))
        j += 1
    bd = Deck(b, in_start=b.beats[bj0], in_end=b.duration, anchors=anchors)

    t_s, t_e = G[0], G[-1]
    span = t_e - t_s
    t_m = G[N // 2]
    half_beat = 0.5 * (G[N // 2] - G[N // 2 - 1])
    if p.acapella:
        # Mashup: A's beat fades out over the first third, B's beat and melody take over
        # underneath A's still-running vocal, B's bass lands once A's bass is gone.
        t_x = t_s + 0.3 * span
        a_deck.add_env("inst", [(t_s, 1.0), (t_s + 0.15 * span, 0.6), (t_x, 0.0)])
        bd.add_env("gain", [(t_s, 0.0), (t_s + 0.15 * span, 0.7), (t_x, 1.0)])
        bd.add_env("low", [(t_x - half_beat, 0.0), (t_x + half_beat, 1.0)])
        bd.add_env("mid", [(t_s, 0.4), (t_x, 1.0)])
        bd.add_env("high", [(t_s, 0.6), (t_x, 1.0)])
    else:
        # Incoming: fader rises over the first third, bass swapped in over one beat at the middle.
        bd.add_env("gain", [(t_s, 0.0), (t_s + 0.12 * span, 0.55), (t_s + 0.25 * span, 0.85), (t_s + 0.38 * span, 1.0)])
        bd.add_env("low", [(t_m - half_beat, 0.0), (t_m + half_beat, 1.0)])
        bd.add_env("mid", [(t_s, 0.3), (t_m, 1.0)])
        bd.add_env("high", [(t_s, 0.5), (t_m, 1.0)])
        # Outgoing: bass out at the middle, then body and air fade, fader last.
        a_deck.add_env("low", [(t_m - half_beat, 1.0), (t_m + half_beat, 0.0)])
        a_deck.add_env("mid", [(t_m, 1.0), (t_e - 0.12 * span, 0.35)])
        a_deck.add_env("high", [(t_m + 0.12 * span, 1.0), (t_e, 0.3)])
        a_deck.add_env("gain", [(t_e - 0.3 * span, 1.0), (t_e - 0.15 * span, 0.75), (t_e, 0.0)])
    # Voices: A until its phrase ends, B from its next phrase start, never both.
    from .vocals import get_vocal_map, phrase_start_in

    if p.a_vox_end is not None:
        # The fade must finish before A's next word starts, or its first syllable leaks.
        vm_a = get_vocal_map(a.path, a)
        nxt_a = [ln.start for ln in vm_a.lines if ln.start > p.a_vox_end + 0.01]
        fade = p.a_vox_fade
        if nxt_a:
            fade = max(0.02, min(fade, nxt_a[0] - p.a_vox_end - 0.02))
        f0 = float(a_deck.to_global(p.a_vox_end))
        f1 = float(a_deck.to_global(p.a_vox_end + fade))
        a_deck.add_env("vox", [(f0, 1.0), (f1, 0.0)])
        a_off = f1
    else:
        a_off = t_s
    if True:
        von = float(bd.to_global(p.b_vox_on)) if p.b_vox_on is not None else -1.0
        if von < a_off + 0.05:
            # A's voice runs later than planned, or no phrase start was found nearby: wait for
            # B's next phrase start however far away (B's beat and melody carry on meanwhile).
            vm = get_vocal_map(b.path, b)
            tb = float(bd.to_track(a_off + 0.05))
            nxt = [t for t in [phrase_start_in(vm, tb, b.duration)] if t is not None]
            nxt += [ln.start for ln in vm.lines if ln.start >= tb]
            von = float(bd.to_global(min(nxt) - 0.03)) if nxt else float(bd.g_end) + 1.0
            von = max(von, a_off + 0.05)
        bd.add_env("vox", [(von - 0.02, 0.0), (von, 1.0)])
    return bd


def _attach_echo_out(a_deck: Deck, b: TrackAnalysis, s: int, p: TransitionPlan | None = None) -> Deck:
    a = a_deck.ta
    t_c = float(a_deck.to_global(a.downbeats[s]))
    beat = 60.0 / a.bpm
    flavor = (p.flavor if p is not None and p.flavor else "echo")
    a_deck.in_end = a.downbeats[s] + 0.02
    a_deck.add_env("gain", [(t_c - 0.005, 1.0), (t_c + 0.01, 0.0)])
    if flavor == "echo":
        a_deck.add_env("low", [(t_c - 2 * beat, 1.0), (t_c, 0.0)])  # roll the bass off over the last 2 beats
        a_deck.echo = (t_c, beat)
    elif flavor == "filter":
        # Sweep A away over 2 bars: bass first, then the body, leaving a thin top.
        a_deck.add_env("low", [(t_c - 8 * beat, 1.0), (t_c - 2 * beat, 0.0)])
        a_deck.add_env("mid", [(t_c - 8 * beat, 1.0), (t_c, 0.15)])
        a_deck.add_env("high", [(t_c - 4 * beat, 1.0), (t_c, 0.5)])
    if p is not None and p.a_vox_end is not None:
        # A's phrase ends just before the cut: stop the vocal there so the echo repeats its last word.
        v0 = float(a_deck.to_global(p.a_vox_end))
        a_deck.add_env("vox", [(v0, 1.0), (v0 + p.a_vox_fade, 0.0)])
    # B drops on a downbeat after the echo starts: at its intro, or straight into its hook.
    entry = p.b_start_bar if p is not None and p.technique == "echo_out" else 0
    drop = b.downbeats[entry]
    start = drop
    if p is not None and p.b_vox_on is not None and p.b_vox_on < drop:
        start = max(0.0, p.b_vox_on)  # let a pickup into the hook play in full
    lead = drop - start
    if flavor == "slam":
        # B's downbeat lands exactly where A stops: no gap, no echo.
        bd = Deck(b, in_start=start, in_end=b.duration, offset=t_c - drop)
        bd.add_env("gain", [(bd.g_start, 0.0), (bd.g_start + 0.01, 1.0)])
    else:
        gap = 2 * beat if flavor == "echo" else beat
        bd = Deck(b, in_start=start, in_end=b.duration, offset=t_c + max(gap, lead + 0.25) - drop)
        bd.add_env("gain", [(bd.g_start, 0.0), (bd.g_start + 0.05, 1.0)])
    if p is not None and p.b_vox_on is not None and p.b_vox_on > start + 0.05:
        # B's beat starts here but its vocal waits for the next phrase, so no half sentence.
        von = float(bd.to_global(p.b_vox_on))
        bd.add_env("vox", [(von - 0.02, 0.0), (von, 1.0)])
    return bd


# --------------------------------------------------------------------------- master limiter

@njit(cache=True)
def _release(g: np.ndarray, coef: float) -> np.ndarray:
    out = np.empty_like(g)
    cur = 1.0
    for i in range(g.shape[0]):
        if g[i] < cur:
            cur = g[i]
        else:
            cur = cur + (g[i] - cur) * coef
        out[i] = cur
    return out


def limit(x: np.ndarray, ceiling_db: float = -1.0, lookahead_ms: float = 5.0, release_ms: float = 150.0) -> np.ndarray:
    """Look-ahead peak limiter: gain falls before a peak arrives and recovers slowly,
    so it never clips and never jumps (pedalboard's Limiter did both on this material)."""
    if x.size == 0:
        return x
    ceiling = 10 ** (ceiling_db / 20)
    peak = np.abs(x).max(axis=0).astype(np.float64)
    need = np.minimum(1.0, ceiling / np.maximum(peak, 1e-9))
    if need.min() >= 1.0:
        return x
    w = max(1, int(lookahead_ms / 1000 * SR))
    g = minimum_filter1d(need, size=2 * w + 1)
    g = _release(g, 1.0 - np.exp(-1.0 / (release_ms / 1000 * SR)))
    g = uniform_filter1d(g, size=w)
    # Averaging can lift the gain a hair above what a peak needs; clamp it back.
    g = np.minimum(g, minimum_filter1d(need, size=2 * w + 1) + 0.0)
    return (x * g.astype(np.float32)).astype(np.float32)


# --------------------------------------------------------------------------- rendering

def _env_values(points: list[tuple[float, float]], t: np.ndarray) -> np.ndarray | None:
    if not points:
        return None
    pt = np.array([p[0] for p in points])
    pv = np.array([p[1] for p in points])
    return np.interp(t, pt, pv).astype(np.float32)


def _deck_sources(d: Deck) -> tuple[np.ndarray, np.ndarray | None]:
    """Loudness-matched full track and (if the deck uses stems) its vocal stem."""
    x = audio.load(d.ta.path)
    gain = np.float32(10 ** ((TARGET_LUFS - d.ta.lufs) / 20) if np.isfinite(d.ta.lufs) else 1.0)
    v = None
    if d.use_stems:
        from .stems import separate_vocals

        v = separate_vocals(d.ta.path, x) * gain
    return x * gain, v


def _deck_drums(d: Deck) -> np.ndarray | None:
    """The drum stem, loudness-matched, if the deck has a "rest" fader and the song has drums."""
    if not (d.use_stems and d.env["rest"]):
        return None
    from .stems import has_drums, separate_drums

    if not has_drums(d.ta.path):
        return None
    gain = np.float32(10 ** ((TARGET_LUFS - d.ta.lufs) / 20) if np.isfinite(d.ta.lufs) else 1.0)
    return separate_drums(d.ta.path) * gain


def _deck_audio(d: Deck, x: np.ndarray | None = None) -> tuple[int, np.ndarray]:
    """Return (global start sample, audio) for one deck after warping.
    `x` is the source to warp (full track, vocal stem or instrumental); defaults to the full track.

    The anchor list can hold several warped stretches (gliding in at the start, gliding
    out at the end). Each warped stretch is time-stretched on its own and the untouched
    audio between them is copied as is, with 20 ms crossfades at every join."""
    if x is None:
        x = _deck_sources(d)[0]
    g0 = d.g_start
    n_out = int(round((d.g_end - g0) * SR))
    y = np.zeros((2, n_out), dtype=np.float32)
    xf = int(0.02 * SR)

    def out_idx(t_in: float) -> int:
        return int(round((float(d.to_global(t_in)) - g0) * SR))

    # Split the deck's own time into raw and warped regions.
    regions: list[tuple[float, float, bool]] = []
    if len(d.anchors) >= 2:
        ain = np.array([a for a, _ in d.anchors])
        aout = np.array([b for _, b in d.anchors])
        rates = np.diff(ain) / np.diff(aout)
        warped = np.abs(rates - 1.0) > 1e-4
        regions.append((d.in_start, ain[0], False))
        k = 0
        while k < len(rates):
            j = k
            while j + 1 < len(rates) and warped[j + 1] == warped[k]:
                j += 1
            regions.append((ain[k], ain[j + 1], bool(warped[k])))
            k = j + 1
        regions.append((ain[-1], d.in_end, False))
    else:
        regions.append((d.in_start, d.in_end, False))
    regions = [(max(t0, d.in_start), min(t1, d.in_end), w) for t0, t1, w in regions]
    regions = [r for r in regions if r[1] - r[0] > 1e-3]
    # Merge neighbouring raw regions (they share an offset only if no warp sits between them).
    merged: list[tuple[float, float, bool]] = []
    for r in regions:
        if merged and not r[2] and not merged[-1][2] and abs(merged[-1][1] - r[0]) < 1e-6:
            merged[-1] = (merged[-1][0], r[1], False)
        else:
            merged.append(r)

    for idx, (t0, t1, is_warp) in enumerate(merged):
        o0, o1 = out_idx(t0), out_idx(t1)
        has_prev, has_next = idx > 0, idx < len(merged) - 1
        if is_warp:
            i0, i1 = int(round(t0 * SR)), min(x.shape[1], int(round(t1 * SR)))
            seg = x[:, i0:i1]
            ts = (np.arange(seg.shape[1]) + i0) / SR
            k = np.clip(np.searchsorted(ain, ts, side="right") - 1, 0, len(rates) - 1)
            fac = rates[k].astype(np.float64)
            w = pedalboard.time_stretch(seg, SR, stretch_factor=fac, high_quality=True)  # the fast engine warbled audibly (user, 2026-12-07)
            n = o1 - o0
            w = w[:, :n] if w.shape[1] >= n else np.pad(w, ((0, 0), (0, n - w.shape[1])))
            w = w.copy()
            # Warped audio fades in and out at its joins; the raw neighbours overlap it.
            if has_prev and xf:
                w[:, :xf] *= np.linspace(0, 1, xf, dtype=np.float32)
            if has_next and xf:
                w[:, -xf:] *= np.linspace(1, 0, xf, dtype=np.float32)
            a, b_ = max(0, o0), min(n_out, o0 + w.shape[1])
            y[:, a:b_] += w[:, a - o0:b_ - o0]
        else:
            # Raw audio extends xf past each join and fades there, completing the crossfade.
            pre = xf if has_prev else 0
            post = xf if has_next else 0
            i0 = int(round(t0 * SR)) - pre
            i1 = int(round(t1 * SR)) + post
            src_a, src_b = max(0, i0), min(x.shape[1], i1)
            seg = np.zeros((2, i1 - i0), dtype=np.float32)
            seg[:, src_a - i0:src_b - i0] = x[:, src_a:src_b]
            if pre:
                seg[:, :pre] *= np.linspace(0, 1, pre, dtype=np.float32)
            if post:
                seg[:, -post:] *= np.linspace(1, 0, post, dtype=np.float32)
            start = o0 - pre
            a, b_ = max(0, start), min(n_out, start + seg.shape[1])
            if b_ > a:
                y[:, a:b_] += seg[:, a - start:b_ - start]
    return int(round(g0 * SR)), y


def _apply_automation(d: Deck, start: int, y: np.ndarray, vox: np.ndarray | None = None
                      ) -> tuple[np.ndarray, np.ndarray | None]:
    """Apply EQ and faders. `y` is the instrumental (or the whole track without stems),
    `vox` the vocal stem; vocals bypass the EQ and follow their own fader."""
    t = (start + np.arange(y.shape[1])) / SR
    band_names = ("low", "mid", "high")
    if any(d.env[b] for b in band_names):
        times = sorted(p[0] for b in band_names for p in d.env[b])
        clusters, cur = [], [times[0], times[0]]
        for tt in times[1:]:
            if tt - cur[1] > 10.0:
                clusters.append(cur)
                cur = [tt, tt]
            else:
                cur[1] = tt
        clusters.append(cur)
        for c0, c1 in clusters:
            lo_t, hi_t = c0 - 2.0, c1 + 2.0
            # If a band stays off after the last breakpoint, the region runs to the deck edge.
            for b in band_names:
                if d.env[b] and d.env[b][-1][0] <= c1 and d.env[b][-1][1] != 1.0:
                    hi_t = t[-1] + 1
                if d.env[b] and d.env[b][0][0] >= c0 and d.env[b][0][1] != 1.0:
                    lo_t = t[0] - 1
            i0 = max(0, int((lo_t - t[0]) * SR))
            i1 = min(y.shape[1], int((hi_t - t[0]) * SR))
            if i1 - i0 < 64:
                continue
            part = y[:, i0:i1].astype(np.float64)
            tt = t[i0:i1]
            low = sosfiltfilt(_LP_LOW, part, axis=-1)
            high = part - sosfiltfilt(_LP_HIGH, part, axis=-1)
            mid = part - low - high
            out = np.zeros_like(part)
            for name, band in (("low", low), ("mid", mid), ("high", high)):
                v = _env_values(d.env[name], tt)
                out += band * (v if v is not None else 1.0)
            y[:, i0:i1] = out.astype(np.float32)
    inst = _env_values(d.env["inst"], t)
    if inst is not None:
        y *= inst
    g = _env_values(d.env["gain"], t)
    if g is not None:
        y *= g
    if vox is not None:
        vv = _env_values(d.env["vox"], t)
        if vv is not None:
            vox *= vv
        if g is not None:
            vox *= g
    return y, vox


def _echo_tail(d: Deck, start: int, y: np.ndarray) -> tuple[int, np.ndarray] | None:
    """Echo of the deck's last beat before its cut. d.echo is (cut time, beat length) or
    (cut time, beat length, kind):
      "out"   (default) eight repeats, each thinner: the old echo out
      "cut"   three repeats from the cut on, high-passed from 500 Hz up, under the next song's
              first beats (a DJ's one-beat echo, then the next track on the one)
      "wash"  no repeats: a short reverb of the last half beat, without bass, so the cut does not
              stop dead and the next song's first hit stays clean
      "three" three clear repeats a beat apart, each softer and thinner, then nothing at all
              (Filter Echo: a silence follows)"""
    if not d.echo:
        return None
    t_c, beat = d.echo[0], d.echo[1]
    kind = d.echo[2] if len(d.echo) > 2 else "out"
    c = int(round(t_c * SR)) - start
    D = int(round(beat * SR))
    src = y[:, max(0, c - D):c].astype(np.float64)
    if src.shape[1] < D // 2:
        return None
    if kind == "wash":
        half = src[:, -D // 2:]
        wet = sosfilt(butter(2, 300, "high", fs=SR, output="sos"), _reverb(half.astype(np.float32)).astype(np.float64), axis=-1)
        wet = wet[:, half.shape[1]:] * 0.35        # only the tail after the dry part
        n = wet.shape[1]
        wet *= np.linspace(1.0, 0.0, n) ** 2
        return start + c, wet.astype(np.float32)
    if kind == "freeze":
        # Reverb freeze: the last beat blooms into a long hall (two passes, about 3 s) that hangs
        # over the next song's first bars, its low end out so the new kick stays clean.
        f32 = src.astype(np.float32)
        wet = _reverb(f32)
        wet = _reverb2(wet, 0.7).astype(np.float64)
        wet = sosfilt(butter(2, 160, "high", fs=SR, output="sos"), wet, axis=-1)[:, src.shape[1]:]
        ref = float(np.sqrt(np.mean(src ** 2))) + 1e-9
        pk = float(np.sqrt(np.mean(wet[:, :D] ** 2))) + 1e-9
        wet *= 0.55 * ref / pk
        wet *= np.linspace(1.0, 0.0, wet.shape[1]) ** 1.6
        return start + c, wet.astype(np.float32)
    if kind == "three":
        one = src[:, -D:]
        one = np.pad(one, ((0, 0), (D - one.shape[1], 0)))
        k = max(1, int(0.004 * SR))
        one[:, :k] *= np.linspace(0.0, 1.0, k)
        one[:, -8 * k:] *= np.linspace(1.0, 0.0, 8 * k)
        reps = [sosfilt(butter(2, f, "high", fs=SR, output="sos"), one, axis=-1) * g
                for f, g in ((300.0, 0.75), (500.0, 0.45), (800.0, 0.25))]
        reps[-1] *= np.cos(0.5 * np.pi * np.linspace(0.0, 1.0, D)) ** 0.5
        return start + c, np.concatenate(reps, axis=1).astype(np.float32)
    repeats, fb, f0, f_step = (8, 0.55, 300.0, 1.5) if kind == "out" else (3, 0.42, 500.0, 1.6)
    tail = np.zeros((2, D * (repeats + 1) + src.shape[1]))
    for k in range(1, repeats + 1):
        hp = butter(2, min(f0 * f_step ** k, 8000), "high", fs=SR, output="sos")
        rep = sosfilt(hp, src, axis=-1) * fb ** k
        pos = (k - 1) * D
        tail[:, pos:pos + rep.shape[1]] += rep
    return start + c, tail.astype(np.float32)


HP_LIFT_DB = 4.0
_HP_LOOP = butter(4, 1200.0, "high", fs=SR, output="sos")
_HP_TAIL = butter(2, 350.0, "high", fs=SR, output="sos")


def _onset_env(m: np.ndarray, hop: int) -> np.ndarray:
    """Positive energy flux of a mono signal per hop: peaks on hits."""
    n = len(m) // hop
    e = np.sqrt(np.mean(m[:n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    return np.maximum(0.0, np.diff(np.log(e), prepend=np.log(e[:1])))


def _zero_cross(m: np.ndarray, i: int, radius: int) -> int:
    """Nearest rising zero crossing to sample i within radius (i itself if there is none)."""
    a, b = max(1, i - radius), min(len(m) - 1, i + radius)
    seg = m[a - 1:b]
    zc = np.nonzero((seg[:-1] <= 0) & (seg[1:] > 0))[0] + a
    return int(zc[np.argmin(np.abs(zc - i))]) if len(zc) else i


def loop_points(src: np.ndarray, i0: int, i1: int) -> tuple[int, int, float]:
    """Careful loop seam: the start snaps to the hit nearest the grid's bar line (within 8 ms),
    the end is placed where the audio repeats that start best (onset envelopes cross-correlated
    within 10 ms of the grid's bar length), and both land on a zero crossing.
    Returns (start, end, seam confidence 0..1: how alike the two seams are)."""
    m = src.mean(axis=0) if src.ndim == 2 else src
    if i0 < 0 or i1 + int(0.08 * SR) >= len(m) or i1 - i0 < int(0.1 * SR):
        return i0, i1, 0.0
    hop = int(0.001 * SR)
    r0, r1 = int(0.008 * SR), int(0.010 * SR)
    win = int(0.06 * SR)
    a = _onset_env(m[i0 - r0 - hop:i0 + r0 + win], hop)
    k = int(np.argmax(a[: 2 * r0 // hop + 1])) if a.size else r0 // hop
    if a.size and a[k] > 3 * (np.median(a) + 1e-6):
        i0 = i0 - r0 - hop + k * hop
    ref = _onset_env(m[i0:i0 + win], hop)
    best, best_c = i1, -1.0
    for lag in range(-r1, r1 + 1, hop):
        j = i1 + lag
        cand = _onset_env(m[j:j + win], hop)
        nn = min(len(ref), len(cand))
        if nn < 8:
            continue
        x, y = ref[:nn] - ref[:nn].mean(), cand[:nn] - cand[:nn].mean()
        c = float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
        if c > best_c:
            best, best_c = j, c
    i0 = _zero_cross(m, i0, int(0.001 * SR))
    i1 = _zero_cross(m, best, int(0.001 * SR))
    return i0, i1, max(0.0, best_c)


LOOP_HOLE_S = 0.08       # a stop this long inside a looped bar is heard as a broken loop...
LOOP_HOLE_DB = 25.0      # ...when the beat falls this far under its own level
LOOP_BACK = (1, 2, 3, 4, 6, 8)   # bars to go back for a solid one


def _hole_s(x: np.ndarray) -> float:
    """Longest stop inside a stretch of beat, seconds."""
    h = int(0.02 * SR)
    m = x.mean(axis=0) if x.ndim == 2 else x
    n = len(m) // h
    if n < 10:
        return 0.0
    e = 10 * np.log10(np.mean(m[:n * h].reshape(n, h) ** 2, axis=1) + 1e-10)
    best = run = 0
    for low in e < np.percentile(e, 75) - LOOP_HOLE_DB:
        run = run + 1 if low else 0
        best = max(best, run)
    return best * h / SR


def _solid_bar(inst: np.ndarray, i0: int, i1: int) -> tuple[int, int]:
    """The bar to loop. The last bar of a section often ends on a short stop before the next one;
    once that is a fill, but looped it cuts out on every pass ("it cuts the loop and something
    bugs", Ozan 2026-12-31: 0.18 s of nothing, four times). Then the nearest earlier bar without
    a stop, at the same level, is looped instead."""
    n = i1 - i0
    here = _hole_s(inst[:, max(0, i0):i1])
    if n < SR or here < LOOP_HOLE_S:
        return i0, i1
    rms = lambda a: 10 * np.log10(np.mean(inst[:, a:a + n] ** 2) + 1e-10)
    for k in LOOP_BACK:
        a = i0 - k * n
        if a < 0:
            break
        if _hole_s(inst[:, a:a + n]) < min(LOOP_HOLE_S, here) and abs(rms(a) - rms(i0)) <= 3.0:
            return a, a + n
    return i0, i1


def _render_loop(lp: Loop, inst_src: np.ndarray, vox_src: np.ndarray | None):
    """Returns (global start sample, instrumental, vocals) for one loop."""
    i0, i1 = int(round(lp.src0 * SR)), int(round(lp.src1 * SR))
    if lp.stems == "inst" and lp.bend is None:
        i0, i1 = _solid_bar(inst_src, i0, i1)
    if lp.bend is None:
        both = inst_src[:, max(0, i0 - SR):i1 + SR] + (vox_src[:, max(0, i0 - SR):i1 + SR] if vox_src is not None else 0)
        off = max(0, i0 - SR)
        j0, j1, conf = loop_points(both, i0 - off, i1 - off)
        lp.seam = conf
        if conf >= 0.3:          # a seam that matches nothing is left on the grid
            i0, i1 = j0 + off, j1 + off
    fac = (i1 - i0) / SR / lp.unit
    pad = int(0.02 * SR)
    total = int(round(sum(lp.pattern) * SR))
    fi, fo = int(0.002 * SR), int(0.004 * SR)
    ring = int(0.012 * SR)           # a repeat rings on this long under the next one's hit: no hole at the join

    def build_bend(x: np.ndarray) -> np.ndarray:
        """All passes back to back, time-stretched with a speed that ramps per sample."""
        seg = x[:, max(0, i0):min(x.shape[1], i1)].astype(np.float32)
        passes = []
        for k in range(len(lp.pattern)):
            piece = seg.copy()
            if k:
                piece[:, :fi] *= np.linspace(0, 1, fi, dtype=np.float32)
            piece[:, -fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
            passes.append(piece)
        src = np.concatenate(passes, axis=1)
        v0, v1 = lp.bend
        speed = v0 + (v1 - v0) * np.arange(src.shape[1]) / src.shape[1]
        # The stretcher starts with a few silent frames while it fills up. Warm it up on the
        # audio just before the loop (at the starting speed) and cut that part off again, so
        # the loop starts with sound and there is no gap where A hands over to it.
        pre = min(max(0, i0), int(0.4 * SR))
        if pre:
            src = np.concatenate([x[:, i0 - pre:i0].astype(np.float32), src], axis=1)
            speed = np.concatenate([np.full(pre, v0), speed])
        w = pedalboard.time_stretch(src, SR, stretch_factor=speed.astype(np.float64), high_quality=True)
        if pre:
            w = w[:, int(round(pre / v0)):]
        out = np.zeros((2, total), dtype=np.float32)
        m = min(total, w.shape[1])
        out[:, :m] = w[:, :m]
        out[:, max(0, m - fo):m] *= np.linspace(1, 0, min(fo, m), dtype=np.float32)
        return out

    def build_plain(x: np.ndarray) -> np.ndarray:
        seg = x[:, max(0, i0):min(x.shape[1], i1 + pad)]
        w = seg if abs(fac - 1) < 1e-4 else pedalboard.time_stretch(seg, SR, stretch_factor=float(fac), high_quality=True)
        out = np.zeros((2, total + pad), dtype=np.float32)
        pos = 0.0
        for k, L in enumerate(lp.pattern):
            n = int(round(L * SR))
            p0 = int(round(pos * SR))
            last = k == len(lp.pattern) - 1
            m = min(n if last else n + ring, w.shape[1], out.shape[1] - p0)
            piece = w[:, :m].astype(np.float32).copy()
            if k:
                piece[:, :fi] *= np.linspace(0, 1, fi, dtype=np.float32)
            f = min(fo if last else ring, m)
            piece[:, m - f:] *= np.linspace(1, 0, f, dtype=np.float32)
            out[:, p0:p0 + m] += piece
            pos += L
        return out[:, :total]

    def build(x: np.ndarray) -> np.ndarray:
        out = build_bend(x) if lp.bend is not None else build_plain(x)
        if lp.hp:
            t = lp.start + np.arange(total) / SR
            wet = _env_values(lp.hp, t)
            out = out * (1 - wet) + sosfiltfilt(_HP_LOOP, out.astype(np.float64), axis=-1).astype(np.float32) * wet
            # The filter takes the bass and with it 5 to 8 dB: lift what is left so the roll holds its level.
            out *= 10 ** (HP_LIFT_DB * wet / 20)
        if getattr(lp, "level", None):
            out = out * _env_values(lp.level, lp.start + np.arange(total) / SR)
        return out.astype(np.float32)

    if lp.stems == "vox":
        vox = build(vox_src) if vox_src is not None else build(inst_src)
        inst = np.zeros_like(vox)
    else:
        inst = build(inst_src)
        vox = build(vox_src) if (lp.stems == "full" and vox_src is not None) else np.zeros_like(inst)
    tail = float(getattr(lp, "tail", 0.0) or 0.0)
    if tail > 0 and total > 64:
        # The release: a reverb of the last half pass (at most 0.4 s), without its low end,
        # fading under whatever comes next. Goes on the instrumental so vocal checks ignore it.
        k = min(total, int(min(0.5 * lp.unit, 0.4) * SR))
        src = (inst + vox)[:, total - k:total].copy()
        src *= np.hanning(2 * k)[k:].astype(np.float32) ** 0.5
        wet = sosfiltfilt(_HP_TAIL, _reverb(src).astype(np.float64), axis=-1).astype(np.float32) * tail
        grow = wet.shape[1] - k
        inst = np.concatenate([inst, np.zeros((2, grow), np.float32)], axis=1)
        vox = np.concatenate([vox, np.zeros((2, grow), np.float32)], axis=1)
        inst[:, total - k:] += wet
    if lp.fade_in:
        secs, lvl = lp.fade_in
        n = min(inst.shape[1], int(secs * SR))
        if n > 1:
            ramp = np.linspace(lvl, 1.0, n, dtype=np.float32)
            inst[:, :n] *= ramp
            vox[:, :n] *= ramp
    return int(round(lp.start * SR)), inst, vox


def platter_curve(pl: Platter, n: int) -> tuple[np.ndarray, np.ndarray]:
    """(track position in seconds, gain) for each of n samples of a platter move."""
    t = np.arange(n) / SR
    u = t / max(pl.dur, 1e-6)
    g = np.ones(n)
    # No two hands move a record the same way (Ozan, 2026-12-12: "always the same"): each move
    # gets its own grab, throw and slowdown, fixed by where it sits so a replan sounds the same.
    rng = np.random.default_rng(int(pl.start * 1000) & 0xFFFFFF)
    if pl.kind == "spinback":
        grab = min(rng.uniform(0.03, 0.08), 0.25 * pl.dur)          # how long the hand takes to stop it
        throw = rng.uniform(2.6, 4.6)                                 # how hard it is thrown back
        curve = rng.uniform(1.5, 2.6)                                 # how fast the throw dies
        v = np.clip((t - grab) / max(pl.dur - grab, 1e-6), 0, 1)
        back = -throw * (1 - v) ** curve
        # A second, smaller push halfway through on some throws, the way a hand nudges a slowing record.
        if rng.random() < 0.4:
            back += -0.8 * throw * np.exp(-((v - rng.uniform(0.35, 0.6)) / 0.08) ** 2) * (1 - v)
        rate = np.where(t < grab, 1 - (1 + throw) * t / grab, back)
        g = np.clip(rng.uniform(1.4, 2.0) * (1 - u), 0, 1)
    elif pl.kind == "brake":
        # A turntable stopping: the motor lets go, the platter's weight carries it on, then it
        # dies. Some stops are quick, some drag; a slight wobble as it slows.
        k = rng.uniform(1.2, 2.3)
        rate = (1 - u) ** k
        rate *= 1 + rng.uniform(0.004, 0.012) * np.sin(2 * np.pi * rng.uniform(0.8, 1.6) * t) * u
        g = np.clip(rng.uniform(2.0, 3.0) * (1 - u), 0, 1)
    else:
        raise ValueError(pl.kind)
    pos = pl.src + np.concatenate([[0.0], np.cumsum(rate[:-1]) / SR])
    return pos, g * pl.gain


@njit(cache=True)
def _vinyl_tone(x: np.ndarray, speed: np.ndarray, sr: float) -> np.ndarray:
    """What a cartridge does to a record moved by hand: the slower it moves, the duller and
    quieter it sounds (a low-pass whose corner follows the speed, and level that falls with it
    below normal speed). Two one-pole stages per channel, coefficients per sample."""
    out = np.empty_like(x)
    for c in range(x.shape[0]):
        s1 = 0.0
        s2 = 0.0
        for i in range(x.shape[1]):
            v = abs(speed[i])
            fc = 16000.0 * v
            if fc < 120.0:
                fc = 120.0
            if fc > 18000.0:
                fc = 18000.0
            a = 1.0 - np.exp(-2.0 * np.pi * fc / sr)
            s1 += a * (x[c, i] - s1)
            s2 += a * (s1 - s2)
            lvl = v ** 0.6 if v < 1.0 else 1.0
            out[c, i] = s2 * lvl
    return out


SCRATCH_LEVEL = 0.7      # against the song around it (1.1 was too loud, 2026-12-30); the pads: LEVEL in scratch.rs


def _render_scratch(pl: Platter, inst_src: np.ndarray, vox_src: np.ndarray | None):
    """The song's own word or hit, scratched (scratch.py), as loud as the song around it: a voice
    stem alone sits far under the beat it is scratched over."""
    voice = pl.stems != "inst" and vox_src is not None
    x = inst_src if not voice else vox_src if pl.stems == "vox" else inst_src + vox_src
    a, b = max(0, int((pl.src - 6) * SR)), min(x.shape[1], int((pl.src + 6) * SR))
    near = inst_src[:, a:b] + (vox_src[:, a:b] if vox_src is not None else 0)
    k = near.shape[1] // (SR // 2)
    level = 0.1
    if k:                                                 # the louder half seconds, not the breaks
        blocks = near[:, :k * (SR // 2)].reshape(2, k, SR // 2)
        level = float(np.percentile(np.sqrt((blocks ** 2).mean(axis=(0, 2))), 70))
    y = scratch.render(x, SR, pl.src + 0.02, pl.dur, pl.beat, pl.style, SCRATCH_LEVEL * pl.gain * level,
                       reach=float(np.clip(1.25 * pl.amp, 0.16, scratch.REACH)), seed=int(pl.src * 1000) & 0xFFFF)
    zero = np.zeros_like(y)
    return int(round(pl.start * SR)), *((zero, y) if voice or pl.stems == "vox" else (y, zero))


def _render_platter(pl: Platter, inst_src: np.ndarray, vox_src: np.ndarray | None):
    """Returns (global start sample, instrumental, vocals) for one platter move."""
    if pl.kind in ("riser", "impact"):
        # src carries the song's root note (Hz) for these kinds. A keyed sample from the user's
        # own pack replaces the synth sound when one is installed (fxpack), at its loudness.
        from . import fxpack

        seed = int(pl.start * 1000) & 0xFFFF
        y = (riser(pl.dur, pl.gain, seed=seed) if pl.kind == "riser"
             else impact(pl.dur, pl.gain, f_end=pl.src or 45.0, seed=seed))
        keyed = fxpack.render(pl.kind, pl.dur, pl.src, y, SR) if pl.src else None
        y = keyed if keyed is not None else y
        return int(round(pl.start * SR)), y, np.zeros_like(y)
    if pl.kind == "throw":
        # The repeats go on the instrumental: they are an effect, not a voice that has to wait its turn.
        y = _throw(pl, vox_src if (pl.stems == "vox" and vox_src is not None) else inst_src)
        return int(round(pl.start * SR)), y, np.zeros_like(y)
    if pl.kind == "scratch":
        return _render_scratch(pl, inst_src, vox_src)
    if pl.kind == "reverse":
        y = _reverse_swell(pl, inst_src + (vox_src if vox_src is not None else 0))
        return int(round(pl.start * SR)), y, np.zeros_like(y)
    n = int(round(pl.dur * SR))
    pos, g = platter_curve(pl, n)
    idx = np.clip(pos * SR, 1, inst_src.shape[1] - 3)
    f = int(0.003 * SR)
    fade = np.ones(n)
    fade[:f] = np.linspace(0, 1, f)
    fade[-f:] = np.linspace(1, 0, f)
    w = (g * fade).astype(np.float32)
    speed = np.gradient(pos) * SR if n > 1 else np.ones(n)

    def read(x: np.ndarray) -> np.ndarray:
        # Cubic (Catmull-Rom) reads: a hand-moved record sweeps through pitches fast, and linear
        # reads alias audibly there.
        i1 = np.floor(idx).astype(np.int64)
        fr = (idx - i1).astype(np.float32)
        p0, p1, p2, p3 = x[:, i1 - 1], x[:, i1], x[:, i1 + 1], x[:, i1 + 2]
        y = p1 + 0.5 * fr * (p2 - p0 + fr * (2 * p0 - 5 * p1 + 4 * p2 - p3 + fr * (3 * (p1 - p2) + p3 - p0)))
        if pl.kind in ("spinback", "brake"):
            # The cartridge: the slower the record moves, the duller it sounds (any direction).
            y = _vinyl_tone(y.astype(np.float64), speed, float(SR)).astype(np.float32)
        return (y * w).astype(np.float32)

    zero = np.zeros((2, n), np.float32)
    if pl.stems == "vox":
        return int(round(pl.start * SR)), zero, read(vox_src if vox_src is not None else inst_src)
    inst = read(inst_src)
    vox = read(vox_src) if (pl.stems == "full" and vox_src is not None) else zero
    if pl.kind in ("spinback", "brake"):
        # A reverb wash behind the spin, ringing on into the next song's drop and dying away.
        wet = _reverb(inst + vox) * 0.4
        inst = np.concatenate([inst, np.zeros((2, wet.shape[1] - n), np.float32)], axis=1) + wet
        vox = np.concatenate([vox, np.zeros((2, wet.shape[1] - n), np.float32)], axis=1)
    return int(round(pl.start * SR)), inst, vox


def _reverb2(wet: np.ndarray, k: float) -> np.ndarray:
    """A reverb's output through the hall once more (k of it) on top of itself: a longer bloom."""
    more = _reverb((wet * k).astype(np.float32))
    return more + np.pad(wet, ((0, 0), (0, more.shape[1] - wet.shape[1])))


def _throw(pl: Platter, x: np.ndarray) -> np.ndarray:
    """Echo throw: one word (amp seconds from src) thrown into a delay, the way a DJ sends the
    last word of a line to the echo as the track leaves. The dry word is not here (the deck plays
    it); only the repeats, one every `beat` global seconds, each quieter, thinner and further to
    one side than the last, ping-ponging left and right. Starts at pl.start (the word's start)."""
    i0 = int(round(pl.src * SR))
    w = max(int(0.08 * SR), int(round(pl.amp * SR)))
    word = x[:, max(0, i0):min(x.shape[1], i0 + w)].astype(np.float64)
    if word.shape[1] < 64:
        return np.zeros((2, int(pl.dur * SR)), np.float32)
    f = min(int(0.006 * SR), word.shape[1] // 4)
    word[:, :f] *= np.linspace(0, 1, f)
    word[:, -4 * f:] *= np.linspace(1, 0, 4 * f)
    mono = word.mean(axis=0)
    D = int(round(pl.beat * SR))
    n = max(int(round(pl.dur * SR)), D * 6 + word.shape[1])
    out = np.zeros((2, n))
    fb = 0.58
    for k in range(1, 7):
        rep = sosfilt(butter(2, min(350.0 * 1.45 ** k, 6000.0), "high", fs=SR, output="sos"), mono)
        rep = sosfilt(butter(2, max(9000.0 / 1.25 ** k, 2500.0), "low", fs=SR, output="sos"), rep)
        pan = 0.5 + (0.32 if k % 2 else -0.32) * min(1.0, 0.4 + 0.2 * k)
        pos = k * D
        if pos >= n:
            break
        m = min(rep.shape[0], n - pos)
        g = pl.gain * fb ** k
        out[0, pos:pos + m] += rep[:m] * g * np.sqrt(2 * (1 - pan))
        out[1, pos:pos + m] += rep[:m] * g * np.sqrt(2 * pan)
    # A little room on the repeats, so they hang in the air instead of ticking.
    wet = sosfilt(butter(2, 400, "high", fs=SR, output="sos"), _reverb(out.astype(np.float32)).astype(np.float64), axis=-1)
    out = np.pad(out, ((0, 0), (0, wet.shape[1] - n))) + 0.25 * wet
    return out.astype(np.float32)


def _reverse_swell(pl: Platter, x: np.ndarray) -> np.ndarray:
    """Reverse reverb: the next song's first hit (src, track seconds) played backwards through a
    reverb, so its own sound swells up out of nothing and ends exactly where the hit lands
    (pl.start + pl.dur). Made from the song itself, not a synth sweep."""
    n = int(round(pl.dur * SR))
    i0 = int(round(pl.src * SR))
    k = max(int(0.12 * SR), int(round(pl.beat * SR)))
    seg = x[:, max(0, i0):min(x.shape[1], i0 + k)].astype(np.float32)
    if seg.shape[1] < 64 or n < 64:
        return np.zeros((2, max(n, 1)), np.float32)
    seg = seg * np.hanning(2 * seg.shape[1])[seg.shape[1]:].astype(np.float32)
    wet = _reverb(np.ascontiguousarray(seg[:, ::-1]))           # reverb of the reversed hit...
    wet = _reverb2(wet, 0.6)                                     # ...twice over: a longer, denser bloom
    sw = np.ascontiguousarray(wet[:, ::-1]).astype(np.float64)   # ...reversed again: it swells into the hit
    sw = sw[:, -n:] if sw.shape[1] >= n else np.pad(sw, ((0, 0), (n - sw.shape[1], 0)))
    sw = sosfilt(butter(2, 180, "high", fs=SR, output="sos"), sw, axis=-1)
    sw *= np.linspace(0.0, 1.0, n) ** 1.5                        # rises fastest at the end
    pk = float(np.sqrt(np.mean(sw[:, -max(1, n // 8):] ** 2))) + 1e-9
    ref = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) + 1e-9
    sw *= pl.gain * ref / pk                                     # its loudest end sits at the hit's level times gain
    f = int(0.004 * SR)
    sw[:, -f:] *= np.linspace(1, 0, f)
    return sw.astype(np.float32)


def riser(dur: float, level: float, seed: int = 0) -> np.ndarray:
    """A noise sweep that builds into a drop: white noise through a band-pass whose centre
    climbs from 300 Hz to 9 kHz, fading up on a curve that rises fastest at the end, slightly
    wider in stereo as it climbs. It stops exactly at `dur` (the drop) with a 5 ms release.
    No pitch and no tempo, so it fits any pair. `level` is the peak RMS (linear, full scale)."""
    n = max(64, int(round(dur * SR)))
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal((2, n)).astype(np.float64)
    u = np.arange(n) / n
    # Block-wise band-pass with a climbing centre (64 blocks: smooth enough to hear as a sweep).
    out = np.zeros_like(noise)
    nb = int(np.clip(n // 1400, 4, 64))
    edges = np.linspace(0, n, nb + 1).astype(int)
    xf = 256                       # each block overlaps its neighbours by 2 * xf, crossfaded
    for k in range(nb):
        a, b = int(edges[k]), int(edges[k + 1])
        fc = 300.0 * (9000.0 / 300.0) ** (((a + b) / 2) / n)
        sos = butter(2, [fc / 1.6, min(fc * 1.6, 0.45 * SR)], "bandpass", fs=SR, output="sos")
        a0 = a - xf if k else 0
        b0 = b + xf if k < nb - 1 else n
        w = np.ones(b0 - a0)
        if k:
            w[:2 * xf] = np.linspace(0, 1, 2 * xf)
        if k < nb - 1:
            w[-2 * xf:] = np.linspace(1, 0, 2 * xf)
        out[:, a0:b0] += sosfiltfilt(sos, noise[:, a0:b0], axis=-1) * w
    side = 0.5 * (out[0] - out[1]) * (0.3 + 0.7 * u)
    mid = 0.5 * (out[0] + out[1])
    out = np.stack([mid + side, mid - side])
    out /= np.sqrt(np.mean(out ** 2)) + 1e-9
    env = u ** 2.2
    rel = int(0.005 * SR)
    env[-rel:] *= np.linspace(1, 0, rel)
    return (out * env * level).astype(np.float32)


def impact(dur: float, level: float, f_end: float = 45.0, seed: int = 0) -> np.ndarray:
    """The hit on a drop: a sub boom whose pitch falls fast onto `f_end` (the song's root note,
    so it sits in key) and dies away, under a short bright crash. `level` is the boom's peak
    (linear, full scale); the crash sits well under it. Mono boom, stereo crash."""
    n = max(64, int(round(dur * SR)))
    t = np.arange(n) / SR
    f = f_end + 1.8 * f_end * np.exp(-t / 0.04)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.5)
    att = int(0.003 * SR)
    boom[:att] *= np.linspace(0, 1, att)
    boom = np.tanh(1.8 * boom) / np.tanh(1.8)          # a little grit, so small speakers hear it too
    rng = np.random.default_rng(seed)
    crash = sosfiltfilt(butter(2, 3500.0, "high", fs=SR, output="sos"), rng.standard_normal((2, n)), axis=-1)
    crash *= np.exp(-t / 0.3)
    crash /= np.sqrt(np.mean(crash[:, : int(0.3 * SR)] ** 2)) + 1e-9
    out = boom[None, :] * level + crash * (0.12 * level)
    rel = min(n, int(0.05 * SR))
    out[:, -rel:] *= np.linspace(1, 0, rel)
    return out.astype(np.float32)


_IR: np.ndarray | None = None


def _reverb(x: np.ndarray) -> np.ndarray:
    """A plain hall: stereo decaying noise (1.6 s, darkened), convolved. Output is longer by the tail."""
    global _IR
    from scipy.signal import fftconvolve, sosfilt
    if _IR is None:
        rng = np.random.default_rng(7)
        t = np.arange(int(1.6 * SR)) / SR
        ir = rng.standard_normal((2, len(t))) * np.exp(-t / 0.42)
        ir = sosfilt(butter(2, 4500, "low", fs=SR, output="sos"), ir, axis=-1)
        ir[:, : int(0.012 * SR)] = 0.0                     # a short pre-delay
        _IR = (ir / np.sqrt((ir ** 2).sum(axis=1, keepdims=True))).astype(np.float32)
    return np.stack([fftconvolve(x[c], _IR[c]) for c in range(2)]).astype(np.float32)


def _merge(start: int, a: np.ndarray, b: np.ndarray, at: int, x: np.ndarray, y: np.ndarray):
    """Add (x, y) placed at `at` into (a, b) placed at `start`, growing the arrays as needed."""
    s0 = min(start, at)
    e0 = max(start + a.shape[1], at + x.shape[1])
    if s0 != start or e0 != start + a.shape[1]:
        na, nb = np.zeros((2, e0 - s0), np.float32), np.zeros((2, e0 - s0), np.float32)
        na[:, start - s0:start - s0 + a.shape[1]] = a
        nb[:, start - s0:start - s0 + b.shape[1]] = b
        a, b, start = na, nb, s0
    a[:, at - start:at - start + x.shape[1]] += x
    b[:, at - start:at - start + y.shape[1]] += y
    return start, a, b


@dataclass
class DeckParts:
    deck_index: int
    title: str
    start: int                  # global start sample of both arrays
    vocals: np.ndarray          # (2, n) vocal stem after automation (zeros if the deck has no stems)
    instrumental: np.ndarray    # (2, n) everything else after automation
    deck: Deck
    echo: tuple[int, np.ndarray] | None = None   # (global start sample, echo-out tail)


def _side_by_side(*jobs):
    """Run the warps of one deck at once: each is a single threaded time stretch that lets other
    Python threads run, and the result is the same sample for sample."""
    from .hardware import render_threads

    n = min(render_threads(), len(jobs))
    if n < 2:
        return [job() for job in jobs]
    with ThreadPoolExecutor(n) as ex:
        return [f.result() for f in [ex.submit(job) for job in jobs]]


def iter_parts(mix: Mix, window: tuple[float, float] | None = None, progress=print):
    """Render decks one at a time (a whole set of decks at once would not fit in memory)."""
    w0, w1 = (0.0, mix.duration) if window is None else window
    for i, d in enumerate(mix.decks):
        first = min([d.g_start] + [lp.start for lp in d.loops])    # a teaser plays before the deck starts
        if d.t_last < w0 or first > w1:
            continue
        progress(f"  rendering deck {i + 1}/{len(mix.decks)}: {d.ta.title}")
        x, v = _deck_sources(d)
        if v is None:
            start, inst = _deck_audio(d, x)
            vox = np.zeros_like(inst)
        else:
            dr = _deck_drums(d)
            jobs = [lambda: _deck_audio(d, x - v), lambda: _deck_audio(d, v)]
            if dr is not None:
                jobs.append(lambda: _deck_audio(d, dr))
            warped = _side_by_side(*jobs)
            del jobs
            (start, inst), (_, vox) = warped[:2]
            if dr is not None:
                # Drums stay; the rest of the instrumental follows its own fader.
                drw = warped[2][1]
                del dr, warped
                rv = _env_values(d.env["rest"], (start + np.arange(inst.shape[1])) / SR)
                inst = drw + (inst - drw) * rv
                del drw
        loops = [_render_loop(lp, x if v is None else x - v, v) for lp in d.loops]
        loops += [_render_platter(pl, x if v is None else x - v, v) for pl in d.platters]
        del x, v
        # Echo source: before EQ and faders (so it is not already filtered away), but with the
        # vocal fader applied so a phrase that was stopped is not echoed past its end.
        vv = _env_values(d.env["vox"], (start + np.arange(vox.shape[1])) / SR) if d.echo else None
        tail = _echo_tail(d, start, inst + (vox * vv if vv is not None else vox))
        inst, vox = _apply_automation(d, start, inst, vox)
        for at, li, lv in loops:
            start, inst, vox = _merge(start, inst, vox, at, li, lv)
        yield DeckParts(i, d.ta.title, start, vox, inst, d, tail)


def render_parts(mix: Mix, window: tuple[float, float] | None = None, progress=lambda *_: None) -> list[DeckParts]:
    return list(iter_parts(mix, window, progress))


def render(mix: Mix, window: tuple[float, float] | None = None, progress=print) -> np.ndarray:
    total = int(mix.duration * SR)
    w0, w1 = (0, total) if window is None else (max(0, int(window[0] * SR)), min(total, int(window[1] * SR)))
    master = np.zeros((2, w1 - w0), dtype=np.float32)

    def add(at: int, sig: np.ndarray) -> None:
        a, b = max(at, w0), min(at + sig.shape[1], w1)
        if b > a:
            master[:, a - w0:b - w0] += sig[:, a - at:b - at]

    for part in iter_parts(mix, window, progress):
        add(part.start, part.instrumental)
        add(part.start, part.vocals)
        if part.echo:
            add(*part.echo)

    out = limit(master)
    if window is None:
        # Drop the render padding: end 0.5 s after the last sound above -70 dBFS.
        loud = np.nonzero(np.abs(out).max(axis=0) > 10 ** (-70 / 20))[0]
        if len(loud):
            out = out[:, :min(out.shape[1], loud[-1] + SR // 2)]
    return out
