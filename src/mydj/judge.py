"""The judge: listens to a rendered transition and says how good it is, in plain words.

It works on audio, not on the plan, so it hears what the room hears. Every check compares the
transition with the ten seconds of song A before it, so a song's own pauses and hits are not
held against the move.

  dip        the level sags at the handover (dead air, a hole between the songs)
  stop       the music stops dead: a sudden fall that the song's own rhythm never has
  bass hole  the low end disappears for a while
  bass clash both basslines play at once (mud)
  flam       two beats play together but are not on the same grid
  voices     two singers at once
  clicks     sample jumps neither song has on its own
  energy     the room loses energy after the switch (B much quieter than A was)
  jump       the level leaps up past what a heavy drop needs

Score 0 to 100, grade A to F, a one-line verdict and the notes behind it. The same function
judges a render in the training tool (tools/train.py) and in the app.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfiltfilt

SR = 44100
HOP = 0.05                         # level frames, seconds
FINE = 0.02                        # frames for the dead-stop check
_LOW = butter(4, 150, "low", fs=SR, output="sos")
SYNCED = ("blend", "mashup", "filter_swap", "loop_roll", "vocal_over_loop", "lyric_loop", "bend",
          "drums_in", "trade", "drum_bridge", "bass_swap")


def _frames_db(x: np.ndarray, hop_s: float, smooth: int = 1) -> np.ndarray:
    hop = max(1, int(hop_s * SR))
    n = len(x) // hop
    if n == 0:
        return np.zeros(0)
    p = np.mean(x[:n * hop].reshape(n, hop) ** 2, 1)
    if smooth > 1:
        p = np.convolve(p, np.ones(smooth) / smooth, mode="same")
    return 10 * np.log10(p + 1e-12)


def _longest(mask: np.ndarray) -> int:
    best = run = 0
    for m in mask:
        run = run + 1 if m else 0
        best = max(best, run)
    return best


def _max_fall(db: np.ndarray, ahead: int) -> tuple[float, int]:
    """Largest fall from one frame to the loudest of the next `ahead` frames (dB), and where."""
    if len(db) <= ahead + 1:
        return 0.0, 0
    nxt = np.lib.stride_tricks.sliding_window_view(db[1:], ahead).max(1)
    fall = db[:len(nxt)] - nxt
    k = int(np.argmax(fall))
    return float(fall[k]), k


def judge(ya: np.ndarray, yb: np.ndarray, w0: float, t_start: float, t_end: float, *,
          tech: str = "", t_drop: float | None = None, va: np.ndarray | None = None,
          vb: np.ndarray | None = None, beat_off_ms: float | None = None, key_distance: int = 0) -> dict:
    """ya, yb: each deck's audio (2, n) over the same window starting at global time w0.
    va, vb: their vocal stems over the window, if known. Returns score, grade, verdict, notes."""
    from .render import limit

    master = limit(ya + yb)
    m = master.mean(0)
    n_fr = len(m) // int(HOP * SR)
    th = w0 + (np.arange(n_fr) + 0.5) * HOP
    lv = _frames_db(m, HOP, smooth=6)                   # 300 ms level
    ref = (th > t_start - 10) & (th < t_start - 0.5)
    win = (th > t_start - 0.5) & (th < t_end + 2.0)
    after = (th > t_end + 2.0) & (th < t_end + 10.0)
    notes: list[tuple[float, str]] = []                 # (penalty, words)
    meas: dict[str, float | int | None] = {}
    if not ref.any() or not win.any():
        return {"score": None, "grade": "?", "verdict": "too short to judge", "notes": [], "m": {}}
    ref_med, ref_min = float(np.median(lv[ref])), float(lv[ref].min())
    meant = tech == "filter_echo"                       # its silence is the move: no dead air, no sudden stop

    # Dip: the quietest 300 ms of the handover against A's own quietest moment before it.
    dip = float(min(0.0, lv[win].min() - ref_min))
    meas["dip_db"] = round(dip, 1)
    if dip < -3 and not meant:
        notes.append(((-dip - 3) * 2.5, f"the level sags {-dip:.0f} dB at the handover"))

    # Jump: louder after the drop than a drop needs.
    jump = float(np.percentile(lv[win | after], 95) - np.percentile(lv[ref], 95))
    meas["jump_db"] = round(jump, 1)
    if jump > 5:
        notes.append(((jump - 5) * 2.0, f"B comes in {jump:.0f} dB louder than A was"))

    # Dead stop: a fall within 20 ms that the next 160 ms never recovers from, beyond what the
    # song's own staccato does before the transition.
    fine = _frames_db(m, FINE)
    tf = w0 + (np.arange(len(fine)) + 0.5) * FINE
    rf, wf = (tf > t_start - 10) & (tf < t_start - 0.5), (tf > t_start - 0.5) & (tf < t_end + 2.0)
    if rf.sum() > 20 and wf.sum() > 20:
        own = np.percentile([_max_fall(fine[k:k + 30], 8)[0] for k in np.nonzero(rf)[0][::5]], 95)
        i0 = int(np.nonzero(wf)[0][0])
        fall, k = _max_fall(fine[wf], 8)
        excess = fall - own
        meas["stop_db"] = round(float(excess), 1)
        if excess > 4 and not meant:
            at = tf[i0 + k] - t_end
            where = "as B lands" if abs(at) < 0.6 else "before the drop" if at < 0 else "after the drop"
            notes.append(((excess - 4) * 1.5, f"the music stops dead {where} ({fall:.0f} dB in 20 ms)"))

    # Bass hole: the low end gone for longer than the song itself ever lets it go.
    low = _frames_db(sosfiltfilt(_LOW, m), HOP, smooth=4)
    if len(low) == len(lv):
        floor = float(np.median(low[ref])) - 15
        own_hole = _longest(low[ref] < floor) * HOP
        hole = _longest(low[win] < floor) * HOP
        meas["bass_hole_s"] = round(max(0.0, hole - own_hole), 2)
        if hole - own_hole > 0.4 and not meant:
            notes.append(((hole - own_hole - 0.4) * 8, f"no bass for {hole:.1f} s"))

    # Bass clash: both decks' low bands loud at once.
    la = _frames_db(sosfiltfilt(_LOW, ya.mean(0)), HOP)
    lb = _frames_db(sosfiltfilt(_LOW, yb.mean(0)), HOP)
    if len(la) and len(lb):
        both = (la > np.percentile(la, 90) - 12) & (lb > np.percentile(lb, 90) - 12)
        clash = float(np.sum(both[:len(win)] & win[:len(both)])) * HOP
        meas["bass_clash_s"] = round(clash, 2)
        if clash > 0.5:
            notes.append(((clash - 0.5) * 4, f"both basslines play together for {clash:.1f} s"))

    if beat_off_ms is not None:
        meas["beat_off_ms"] = beat_off_ms
        if beat_off_ms > 25:
            notes.append((min(30.0, (beat_off_ms - 25) * 0.4), f"the two beats flam ({beat_off_ms:.0f} ms apart)"))

    # Abrupt switch: how much the sound's colour changes in the quarter second across the drop,
    # against how much it changes across A's own bar lines. A heavy drop changes it; a rough one
    # changes everything at once with nothing leading in or ringing out.
    if t_drop is not None:
        def colour(t: float) -> np.ndarray | None:
            i0, i1 = int((t - w0) * SR), int((t - w0 + 0.25) * SR)
            if i0 < 0 or i1 > len(m):
                return None
            sp = np.abs(np.fft.rfft(m[i0:i1] * np.hanning(i1 - i0))) ** 2
            f = np.fft.rfftfreq(i1 - i0, 1 / SR)
            edges = np.geomspace(40, 16000, 13)
            bands = np.array([sp[(f >= a) & (f < b)].sum() for a, b in zip(edges, edges[1:])])
            return 10 * np.log10(bands + 1e-9)

        def change(t: float) -> float | None:
            a, b = colour(t - 0.25), colour(t + 0.02)
            if a is None or b is None:
                return None
            return float(np.mean(np.abs(a - b)))

        own = [change(t) for t in np.arange(t_start - 10, t_start - 1, 240.0 / 120.0)]
        own = [x for x in own if x is not None]
        at = change(t_drop)
        if own and at is not None:
            ab = at - float(np.percentile(own, 90))
            meas["abrupt_db"] = round(ab, 1)
            if ab > 3 and not meant:
                notes.append(((ab - 3) * 2.0, f"the switch is abrupt: the whole sound changes at once ({ab:.0f} dB)"))

    # Two voices at once.
    if va is not None and vb is not None:
        a_on = _frames_db(va.mean(0), HOP, 4)
        b_on = _frames_db(vb.mean(0), HOP, 4)
        if len(a_on) and len(b_on):
            k = min(len(a_on), len(b_on), len(win))
            both = ((a_on[:k] > np.percentile(a_on, 95) - 18) & (b_on[:k] > np.percentile(b_on, 95) - 18)
                    & (a_on[:k] > -45) & (b_on[:k] > -45))
            ov = float(np.sum(both & win[:k])) * HOP
            meas["voices_s"] = round(ov, 2)
            if ov > 0.3:
                notes.append(((ov - 0.3) * 10, f"two voices sing at once for {ov:.1f} s"))

    # Clicks: master jumps neither deck explains.
    dm = np.abs(np.diff(master, axis=1)).max(0)
    own_d = np.abs(np.diff(ya, axis=1)).max(0) + np.abs(np.diff(yb, axis=1)).max(0)
    clicks = int(np.sum(dm > own_d + 0.05))
    meas["clicks"] = clicks
    if clicks:
        notes.append((3.0 * min(clicks, 5), f"{clicks} click{'s' * (clicks > 1)}"))

    # Energy: the room should not deflate after the switch.
    if after.any():
        en = float(np.median(lv[after]) - ref_med)
        meas["energy_db"] = round(en, 1)
        if en < -6:
            notes.append(((-en - 6) * 1.5, f"B plays {-en:.0f} dB softer than A did: the room deflates"))

    if key_distance >= 4 and tech in SYNCED and t_end - t_start > 4:
        notes.append((3.0, f"keys {key_distance} steps apart while both play"))

    pen = sum(p for p, _ in notes)
    score = int(round(max(0.0, 100.0 - pen)))
    grade = "A" if score >= 90 else "B" if score >= 80 else "C" if score >= 70 else "D" if score >= 60 else "F"
    notes.sort(key=lambda x: -x[0])
    if not notes:
        verdict = "clean: the level holds, the low end carries through, one voice at a time"
    else:
        verdict = notes[0][1]
    return {"score": score, "grade": grade, "verdict": verdict, "notes": [w for _, w in notes], "m": meas}


# --------------------------------------------------------------------------- memory of verdicts

_lock = threading.Lock()
_memo: tuple[float, dict] | None = None
MOVE_CAP = 1.5          # most the judge's average can move a move's score (a thumb is worth more)


def judge_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "judge.jsonl"


def record(a_fp: str, b_fp: str, move: str, mood: str, verdict: dict, source: str = "train") -> None:
    row = {"t": int(time.time()), "a": a_fp, "b": b_fp, "move": move, "mood": mood, "src": source,
           "score": verdict.get("score"), "grade": verdict.get("grade"), "verdict": verdict.get("verdict"),
           "m": verdict.get("m", {})}
    f = judge_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    with _lock, f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _load() -> dict:
    """{"move": {move: [scores]}, "pair": {(a, b, move): score}}, the latest score per pair."""
    global _memo
    f = judge_path()
    try:
        mt = f.stat().st_mtime
    except OSError:
        return {"move": {}, "pair": {}}
    if _memo and _memo[0] == mt:
        return _memo[1]
    pair: dict = {}
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("score") is None:
            continue
        pair[(r["a"], r["b"], r["move"])] = float(r["score"])
    move: dict[str, list[float]] = {}
    for (_, _, mv), s in pair.items():
        move.setdefault(mv, []).append(s)
    out = {"move": move, "pair": pair}
    _memo = (mt, out)
    return out


def adjust(cands, a_fp: str, b_fp: str) -> None:
    """What the judge has learned: a move that keeps scoring low loses points (it shrinks toward
    zero with few verdicts), and a pair it already heard go badly with a move avoids that move."""
    d = _load()
    if not d["move"]:
        return
    allv = [s for v in d["move"].values() for s in v]
    mean_all = float(np.mean(allv)) if allv else 75.0
    for p in cands:
        v = d["move"].get(p.technique)
        if v:
            k = len(v) / (len(v) + 6.0)               # few verdicts: a nudge
            p.score += float(np.clip(k * (np.mean(v) - mean_all) / 10.0, -MOVE_CAP, MOVE_CAP))
        s = d["pair"].get((a_fp, b_fp, p.technique))
        if s is not None and s < 60:
            p.score -= 4.0
            p.reasons.append(f"(the judge heard this pair go badly with this move: {s:.0f}/100)")


def _bootstrap_live_swap() -> None:
    """An engine started before serve.py could swap itself in live: give it that ability now.
    The engine reloads this module when it changes; if the running session's module has no
    reload_self, its new code is loaded beside it and swapped in once. From then on the engine
    keeps serve.py current by itself, and this does nothing."""
    import gc
    import importlib.util
    import sys
    from pathlib import Path

    main = sys.modules.get("__main__")
    Session = getattr(main, "Session", None)
    if Session is None or hasattr(main, "reload_self") or getattr(main, "__file__", "").endswith("judge.py"):
        return
    live = next((o for o in gc.get_objects() if type(o) is Session), None)
    if live is None:
        return
    spec = importlib.util.spec_from_file_location("mydj._serve_boot", Path(__file__).with_name("serve.py"))
    new = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(new)
    live.__dict__["_self_mtime"] = 0.0   # differs from the file: the first call swaps everything
    # This runs inside the engine's module reload, which holds the compute lock the swap needs:
    # swap from a thread of its own once that lock is free.
    import threading

    threading.Thread(target=new.reload_self, args=(live,), daemon=True, name="live-swap").start()


try:
    _bootstrap_live_swap()
except Exception as _e:  # noqa: BLE001 - a failed bootstrap leaves the engine as it was
    import sys as _sys
    print(f"live swap bootstrap failed: {_e}", file=_sys.stderr)

