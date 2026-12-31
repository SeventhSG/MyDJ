"""Moods: how the DJ should play the room.

The user picks one before the set starts (or lets the engine decide):
  chill   long smooth blends and mashups, songs play almost to the end, no rolls.
  normal  mostly blends and mashups, loops and echoes as seasoning.
  hype    the normal mood's smooth handovers with more drive: shorter plays, songs left after
          their best part, B lands on its hook, energy climbs through the set.
  auto    the engine reads each pair of songs and where it is in the set: it warms up,
          peaks around two thirds in, and eases off at the end.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass(frozen=True)
class Mood:
    name: str
    base: dict = field(default_factory=dict)  # score per move
    blend_bars: int = 8
    blend_max_s: float = 22.0      # longer than this, a blend halves
    play_from: float = 0.8         # earliest exit, as a fraction of A's body (landing to outro)
    exit_target: float = 1.0       # preferred exit, fraction of A's body (1.0 = where the outro starts)
    exit_slope: float = 0.12       # score lost per bar away from the target
    loop_ration: float = 2.5       # penalty per earlier loop move
    repeat_pen: float = 5.0        # penalty for repeating the previous move
    hook_bonus: float = 0.0        # extra for landing on B's hook
    arc: str = "wave"              # energy shape of the running order
    min_play_s: float = 90.0       # each song plays at least this long after it lands
    # How much of a song plays (v14, after the night 2 listen: "full song after full song ain't
    # right"). A song may leave once its biggest hook has played, and aims for the end of this
    # many choruses from there. 99 keeps the old rule: play to the outro.
    hooks_before_exit: int = 99
    # Full vibe mix (experimental): every song leaves at most this many seconds after it lands.
    # 0 is off: songs play as long as the mood says.
    max_play_s: float = 0.0
    fade_bars: int = 2             # length of a fade (no beatmatch), in A's bars
    bend_bars: int = 4             # length of a tempo bend on a loop, in A's bars
    # Time budgets: a transition is sized in seconds, then rounded down to 1, 2, 4 or 8 bars,
    # so an upbeat song changes quickly and only a slow one gets a long blend.
    roll_ration: float = 0.0       # extra penalty per roll in the last eight handovers
    fade_s: float = 6.0
    bend_s: float = 7.0
    # v8 (2026-12-08, after research and the user's notes): no scratch, spinback or brake as a
    # transition on its own (the scratch lives on inside loops); the old echo out (A's echo,
    # then two beats of nothing but echo before B) is off: it is replaced by echo_cut (one beat
    # of echo, B lands on the one under it) and cut (B's first hit lands on the one as A ends
    # its phrase). A fade is only for songs that really do not fit together.


OFF = -20.0
# Echo cut and cut on the one are last resorts (listening, v8 to v11: they "so rarely fit the
# song"). The planner drops them whenever any other move can work; this low score only orders them.
LAST = -9.0
# drum_bridge is off: in tests (v13) its two drum kits flammed (up to 750 ms) and sparse intro
# drums left holes. The code stays for a later round.
MOODS = {
    "chill": Mood(
        "chill",
        base={"blend": 5.5, "mashup": 3.5, "filter_swap": 3.5, "vocal_over_loop": 2.0, "loop_roll": -3.0,
              "echo_cut": LAST, "cut": LAST, "fade": -3.0, "bend": 2.0, "lyric_loop": 3.0, "roll_drop": -1.5, "drums_in": 3.0, "trade": OFF, "drum_bridge": OFF, "acapella_drop": OFF,
              "ease": 0.5, "bass_swap": 3.5, "filter_out": 0.0,
              "echo_out": OFF, "scratch_in": OFF, "spinback": OFF, "brake": OFF,
              # djmoves (2026-12-13; after Ozan's listen: drop swap and reverse swell off, cuts rare, double drop up)
              "drop_swap": OFF, "vocal_throw": -1.0, "reverse_in": OFF, "stutter_in": OFF, "gate_chop": OFF, "scratch_out": OFF, "freeze_wash": 0.5, "ride": 4.5, "double_drop": 2.0, "juggle": OFF},
        blend_bars=8, blend_max_s=20.0, play_from=0.85, exit_target=1.0, exit_slope=0.12,
        loop_ration=4.0, repeat_pen=2.0, hook_bonus=0.0, arc="steady", min_play_s=120.0, fade_bars=4, bend_bars=8,
        hooks_before_exit=99,
        fade_s=10.0, bend_s=12.0),
    "normal": Mood(
        "normal",
        base={"blend": 5.0, "mashup": 4.0, "filter_swap": 3.5, "vocal_over_loop": 4.0, "loop_roll": -1.0,
              "echo_cut": LAST, "cut": LAST, "fade": -4.0, "bend": 2.0, "lyric_loop": 5.0, "roll_drop": 0.5, "drums_in": 2.0, "trade": 0.5, "drum_bridge": OFF, "acapella_drop": 0.5,
              "ease": -1.5, "bass_swap": 3.0, "filter_out": -1.5,   # 2026-12-12: "too much ease and filter_out"; 12-13: "ease aint the best"
              "echo_out": OFF, "scratch_in": OFF, "spinback": OFF, "brake": OFF,
              # djmoves (2026-12-13; after Ozan's listen: drop swap and reverse swell off, cuts rare, double drop up)
              "drop_swap": OFF, "vocal_throw": -0.5, "reverse_in": OFF, "stutter_in": 0.0, "gate_chop": 1.0, "scratch_out": 0.0, "freeze_wash": -3.0, "ride": 3.5, "double_drop": 5.0, "juggle": 1.5},
        blend_bars=8, blend_max_s=16.0, play_from=0.8, exit_target=1.0, exit_slope=0.2,
        loop_ration=2.5, repeat_pen=5.0, hook_bonus=0.0, arc="wave", min_play_s=60.0, fade_bars=2,
        # 2026-12-13, "more transitions": real DJs play a song 88 to 102 s (median, mined mixes); MyDJ
        # played 115 s waiting for a second chorus. Leave after the best one now.
        fade_s=7.0, bend_s=8.0, hooks_before_exit=1),
    # 2026-12-29 ("the transitions are so bad overall ... way more smoother like the normal one"):
    # hype keeps its energy in the songs, the rising arc, the shorter plays and B's hooks. Its
    # handovers are the normal mood's: blends as long as a phrase, tempo rides, bends, and rolls,
    # chops and scratches as a moment, not every third handover.
    "hype": Mood(
        "hype",
        base={"blend": 5.0, "mashup": 4.0, "filter_swap": 3.5, "vocal_over_loop": 4.0, "loop_roll": -1.5,
              "echo_cut": LAST, "cut": LAST, "fade": -5.0, "bend": 3.0, "lyric_loop": 4.5, "roll_drop": -2.0, "drums_in": 3.0, "trade": 1.0, "drum_bridge": OFF, "acapella_drop": 0.5,
              "ease": -1.5, "bass_swap": 3.0, "filter_out": -1.0,
              "echo_out": OFF, "scratch_in": OFF, "spinback": OFF, "brake": OFF,
              "drop_swap": OFF, "vocal_throw": -0.5, "reverse_in": OFF, "stutter_in": -1.0, "gate_chop": -1.0, "scratch_out": -1.5, "freeze_wash": OFF, "ride": 4.0, "double_drop": 5.5, "juggle": 1.0},
        blend_bars=8, blend_max_s=13.0, play_from=0.7, exit_target=0.95, exit_slope=0.15,
        loop_ration=2.5, repeat_pen=5.0, hook_bonus=2.5, arc="rise", min_play_s=50.0, fade_bars=2,
        fade_s=6.0, bend_s=8.0, hooks_before_exit=1, roll_ration=1.5),
}
NAMES = ("chill", "normal", "hype", "auto")


def get(name: str) -> Mood:
    if name not in MOODS:
        raise ValueError(f"unknown mood {name!r}, pick one of {', '.join(NAMES)}")
    return MOODS[name]


# --------------------------------------------------------------------------- how a song wants to be mixed

LOOSE_OFFBEAT = 0.2        # share of beats more than 3% off the song's beat length: a drummer or a
                           # rubato singer, not a machine (one beatless intro or outro stays below it)
LOOSE_IRREGULAR = 0.25     # or this share of 8-bar spans does not keep the song's own bar length
CLUB_VOCAL = 0.35          # club tracks are mostly instrumental...
CLUB_STABILITY = 0.015     # ...on a machine-tight grid...
CLUB_TEMPO = (112.0, 140.0)  # ...at house and EDM tempo
VOCAL_LED = 0.6            # share of bars with a voice in them, above this the song is vocal-led


def fold_bpm(bpm: float) -> float:
    """Tempo folded into one octave: rap at 75 and 150 BPM feel the same."""
    while bpm < 85:
        bpm *= 2
    while bpm >= 170:
        bpm /= 2
    return bpm


def grid_irregular(ta, tol: float = 0.02) -> float:
    """Share of 8-bar spans (on 4-bar lines) whose length is off the local bar length by more than tol."""
    db = np.asarray(ta.downbeats, float)
    bars = np.diff(db)
    spans = range(0, max(0, len(db) - 9), 4)
    off = []
    for b in spans:
        ref = float(np.median(bars[max(0, b - 8):min(len(bars), b + 16)]))
        off.append(abs((db[b + 8] - db[b]) / (8 * ref) - 1) > tol)
    return float(np.mean(off)) if off else 1.0


_STYLE: dict[str, str] = {}


def style(ta, vm) -> str:
    """How a song wants to be mixed, from what the analysis hears:
      loose  the beat grid wanders (live drums, ballads, irregular meters): never beatmatched,
             it leaves on an echo or a phrase-aligned fade
      club   machine-tight, mostly instrumental, house or EDM tempo: long phrase-aligned blends
      vocal  a voice in most bars (rap, most pop): short, tight moves
      song   everything else"""
    key = ta.fingerprint
    if key not in _STYLE:
        act = float(np.mean(vm.bar_activity)) if vm is not None and len(vm.bar_activity) else 0.0
        beats = np.diff(np.asarray(ta.beats, float))
        offbeat = float(np.mean(np.abs(beats / np.median(beats) - 1) > 0.03)) if len(beats) else 1.0
        if offbeat > LOOSE_OFFBEAT or grid_irregular(ta) > LOOSE_IRREGULAR:
            _STYLE[key] = "loose"
        elif act < CLUB_VOCAL and ta.beat_stability < CLUB_STABILITY and CLUB_TEMPO[0] <= fold_bpm(ta.bpm) <= CLUB_TEMPO[1]:
            _STYLE[key] = "club"
        elif act >= VOCAL_LED:
            _STYLE[key] = "vocal"
        else:
            _STYLE[key] = "song"
    return _STYLE[key]


# ---- soft songs: ballads and chill tracks get smooth moves, not club tricks (listening, v12:
# Don't Speak and Sun "mixing with aggressive methods of clubbing").
SOFT_GENRES = ("chill", "ballad", "slow", "acoustic", "lofi", "lo-fi", "ambient", "soft", "love",
               "sad", "piano", "unplugged", "downtempo", "romantic", "slowed")
SOFT_DRUMS_DB = -10.0      # drums this far under the song's loudness: a soft song
SOFT_MAX_BPM = 140.0       # hardstyle kicks fool the drum stem (they measure quiet): fast songs are not soft by sound
SOFT_MAX_SUB_DB = -3.0     # trap hits with 808 sub-bass, which the drum stem misses: a song with
                           # more sub-bass than this (share of energy under 100 Hz) is not soft
# Score change per move when either song is soft.
SOFT_ADJ = {"roll_drop": -8.0, "trade": -6.0, "ease": 2.5, "filter_out": 1.0, "bass_swap": 1.0, "lyric_loop": -8.0, "loop_roll": -5.0,
            "vocal_over_loop": -2.0, "echo_cut": -4.0, "cut": -4.0, "mashup": -2.0,
            "blend": 2.0, "bend": 1.5, "drums_in": 1.5, "filter_swap": 1.0, "fade": 1.0,
            "acapella_drop": -5.0, "drum_bridge": 0.5,
            "drop_swap": -4.0, "vocal_throw": 0.5, "reverse_in": 1.0, "stutter_in": -6.0, "gate_chop": -6.0,
            "scratch_out": -6.0, "freeze_wash": 3.0, "ride": 2.0, "double_drop": -3.0, "juggle": -6.0}
_DRUMS: dict[str, float | None] = {}


def drum_level(ta) -> float | None:
    """How hard the drums hit in the body of the song: the drum stem's upper-quartile level in
    half seconds, in dB against the song's loudness. Cached next to the stems; None without one."""
    import json

    fp = ta.fingerprint
    if fp in _DRUMS:
        return _DRUMS[fp]
    v = None
    try:
        from .stems import drums_path, stems_dir
        f = stems_dir() / f"{fp}_drumlvl.json"
        if f.exists():
            v = float(json.loads(f.read_text(encoding="utf-8")))
        else:
            dp = drums_path(ta.path)
            if dp.exists():
                import soundfile as sf
                d, sr = sf.read(str(dp), dtype="float32", always_2d=True)
                d = d.mean(1)
                hop = max(1, sr // 2)
                n = len(d) // hop
                if n > 4:
                    rms = np.sqrt(np.mean(d[:n * hop].reshape(n, hop) ** 2, 1) + 1e-12)
                    v = float(20 * np.log10(np.percentile(rms, 75) + 1e-9) - ta.lufs)
                    f.write_text(json.dumps(round(v, 2)), encoding="utf-8")
    except Exception:  # noqa: BLE001 - no level means "not known to be soft"
        v = None
    _DRUMS[fp] = v
    return v


_SUB: dict[str, float | None] = {}


def sub_share(ta) -> float | None:
    """Share of the song's energy between 25 and 100 Hz, in dB (808s and sub-bass push it up).
    Cached next to the stems; None if the song cannot be read."""
    import json

    fp = ta.fingerprint
    if fp in _SUB:
        return _SUB[fp]
    v = None
    try:
        from .stems import stems_dir
        f = stems_dir() / f"{fp}_sub.json"
        if f.exists():
            v = float(json.loads(f.read_text(encoding="utf-8")))
        else:
            from . import audio
            m = audio.load(ta.path).mean(0)
            n = 1 << 14
            if len(m) > 4 * n:
                fr = np.fft.rfftfreq(n, 1 / audio.SR)
                w = np.hanning(n)
                lo = tot = 0.0
                for h in range(0, len(m) - n, max(1, len(m) // 60)):
                    sp = np.abs(np.fft.rfft(m[h:h + n] * w)) ** 2
                    lo += float(sp[(fr > 25) & (fr < 100)].sum())
                    tot += float(sp[fr > 25].sum())
                v = float(10 * np.log10(lo / tot + 1e-12))
                f.write_text(json.dumps(round(v, 2)), encoding="utf-8")
    except Exception:  # noqa: BLE001
        v = None
    _SUB[fp] = v
    return v


def soft(ta, vm, genre: str = "") -> str | None:
    """Why a song wants smooth moves only (None if it does not): a soft genre tag, or soft drums."""
    g = (genre or "").lower()
    if any(w in g for w in SOFT_GENRES):
        return f"tagged {genre}"
    dl = drum_level(ta)
    if dl is None or ta.bpm >= SOFT_MAX_BPM:
        return None
    sub = sub_share(ta)
    if sub is None or sub > SOFT_MAX_SUB_DB:
        return None
    if dl <= SOFT_DRUMS_DB:
        return "its drums are soft"
    if dl <= SOFT_DRUMS_DB + 2 and style(ta, vm) == "loose":
        return "a loose, live beat with soft drums"
    return None


def fit_bars(seconds: float, bar_s: float, most: int = 8) -> int:
    """The longest of 1, 2, 4 or 8 bars (up to `most`) that fits in `seconds`."""
    n = most
    while n > 1 and n * bar_s > seconds:
        n //= 2
    return n


def blend_shape(mood: Mood, sa: str, sb: str) -> tuple[int, float]:
    """(bars, longest seconds) for a blend between songs of styles sa and sb."""
    if sa == sb == "club":
        return 2 * mood.blend_bars, 2 * mood.blend_max_s
    if sa == sb == "vocal":
        return max(4, mood.blend_bars // 2), mood.blend_max_s
    return mood.blend_bars, mood.blend_max_s


# --------------------------------------------------------------------------- track energy

def track_energy(tracks) -> np.ndarray:
    """How hard each song hits, relative to the rest of the playlist (about -1.5 to 1.5).

    Tempo folded into one octave (rap at 75 and 150 BPM feel the same), how much of the song
    sits at its loud level, and how much bass it carries."""
    feats = []
    for t in tracks:
        e = np.asarray(t.bar_energy_db, dtype=float)
        b = np.asarray(getattr(t, "bar_bass_db", e), dtype=float)
        feats.append([fold_bpm(t.bpm), float(np.mean(e >= -4.0)), float(np.mean(b))])
    f = np.asarray(feats)
    z = (f - f.mean(0)) / (f.std(0) + 1e-9)
    return z @ np.array([0.45, 0.35, 0.20])


Journey = tuple[tuple[int, int], ...]


def parse_journey(raw) -> Journey:
    """Positions and levels are percentages. Validate before analyzing any tracks."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not 2 <= len(raw) <= 32:
        raise ValueError("A set timeline needs 2 to 32 points.")
    points = []
    for pair in raw:
        if (not isinstance(pair, list) or len(pair) != 2
                or any(type(v) is not int or not 0 <= v <= 100 for v in pair)):
            raise ValueError("Each timeline point needs a position and energy from 0 to 100.")
        if points and pair[0] <= points[-1][0]:
            raise ValueError("Timeline positions must increase.")
        points.append(tuple(pair))
    if points[0][0] != 0 or points[-1][0] != 100:
        raise ValueError("The timeline must cover the whole set.")
    return tuple(points)


def arc_target(x: float, arc: str | Journey) -> float:
    """Wanted energy at position x (0 = first song, 1 = last), in the same units as track_energy."""
    if isinstance(arc, tuple) and arc:
        position = min(100.0, max(0.0, 100 * x))
        for (start, a), (end, b) in zip(arc, arc[1:]):
            if position <= end:
                t = (position - start) / (end - start)
                level = a + (b - a) * t * t * (3 - 2 * t)
                return (level - 50) * 0.03
    if arc == "rise":
        return -1.0 + 2.2 * min(1.0, x / 0.85) - (0.6 * (x - 0.85) / 0.15 if x > 0.85 else 0.0)
    if arc == "wave":
        # Warm-up, first peak, breather, final peak and release.
        return float(np.interp(x, (0, 0.22, 0.43, 0.6, 0.88, 1), (-0.9, 0.15, 1.05, -0.45, 1.3, 0.35)))
    return 0.0  # steady: no shape, only smooth steps


def journey_moods(curve: Journey, total: int) -> list[str]:
    """Span all handovers. A two-song set has just the closing transition."""
    if not curve:
        return []
    levels = (arc_target(i / (total - 2) if total > 2 else 1, curve) for i in range(total - 1))
    return ["chill" if e < -0.5 else "hype" if e > 0.5 else "normal" for e in levels]


def auto_mood(x: float, ea: float, eb: float) -> Mood:
    """Mood for one transition when the engine decides: where the set is and how hard both songs hit."""
    heat = 0.5 * (ea + eb) + 0.8 * arc_target(x, "wave")
    if heat > 0.55:
        return MOODS["hype"]
    if heat < -0.6:
        return MOODS["chill"]
    return MOODS["normal"]
