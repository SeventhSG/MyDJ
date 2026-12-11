"""Score the mixing engine without rendering whole mixes.

Planning is cheap and rendering is heavy, so most numbers come from plans:
  - many A to B pairs, each planned like a two-song set (build_live_mix, with its relaxations)
  - short playlists, ordered with plan_order and planned with build_live_mix, per mood
and only a few short windows (one transition each, about 40 s) are rendered to check that
the plans sound the way they say: beat offset, bass overlap, clicks, vocal overlap.

Only songs that are already analysed (grid, stems, vocal map, hooks) are used, so the
harness never starts stem separation.

Per transition it measures:
  fallback    no clean move was found (score -99)
  mid-verse   A stops before its verse or hook is done, or B's voice comes in partway
  locked      both songs run at one shared tempo; hold is how far each is pushed (%)
  glide       the fastest tempo change a song makes while it plays (% per 8 s)
  moves       technique mix, repeats in a row, echo share, turntable moves
  play time   seconds each song plays on its own between transitions
  grid        beatmatched moves on a song whose beat grid is not steady

Songs are grouped by sound (tempo, grid steadiness, vocal density, band balance,
brightness) with k-means. Name the groups with --names, a JSON file {"0": "name", ...}.

Usage:
  python tools/eval_engine.py <folders...> [--seed 7] [--pairs 240] [--playlists 10]
         [--size 8] [--render 6] [--out results.json] [--names names.json]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

MOODS = ("chill", "normal", "hype", "auto")
# Moves that put two songs on one beat (a loose beat grid must never be in one of these).
SYNCED = ("blend", "mashup", "filter_swap", "loop_roll", "vocal_over_loop", "lyric_loop", "scratch_in", "bend", "drum_bridge",
          "drums_in", "trade", "bass_swap")
HANDS = ("spinback", "brake", "scratch_in")
GLIDE_WINDOW_S = 8.0
GLIDE_AUDIBLE_PCT = 1.0      # a song changing speed by more than this within 8 s is heard
LOOSE_STABILITY = 0.03       # beat interval spread above this: played by hand, not a machine
LOOSE_IRREGULAR = 0.25       # or this share of its 8-bar spans do not keep the bar length
# Kept here rather than imported, so the same harness scores an older copy of the engine.


# --------------------------------------------------------------------------- songs

def load_songs(folders: list[str]):
    from mydj import audio
    from mydj.analysis import analyze_file, cache_dir, fingerprint
    from mydj.planner_vocal import load_context
    from mydj.stems import stems_dir, vocals_path
    from mydj.vocals import VOCALMAP_VERSION

    tracks, ctx, skipped = [], [], []
    for folder in folders:
        for f in audio.find_audio_files(Path(folder)):
            fp = fingerprint(f.resolve())
            vmap = stems_dir() / f"{fp}_vocalmap.json"
            ready = ((cache_dir() / f"{fp}.json").exists() and vocals_path(f).exists() and vmap.exists()
                     and json.loads(vmap.read_text(encoding="utf-8")).get("version") == VOCALMAP_VERSION
                     and any(stems_dir().glob(f"{fp}_hooks*.json")))
            if not ready:
                skipped.append(f.stem)
                continue
            ta = analyze_file(f)
            tracks.append(ta)
            ctx.append(load_context(ta))
    return tracks, ctx, skipped


def irregular_share(ta, tol: float = 0.02) -> float:
    """Share of 8-bar spans whose length is off the local bar length by more than tol."""
    db = np.asarray(ta.downbeats, float)
    bars = np.diff(db)
    off = []
    for b in range(0, max(0, len(db) - 9), 4):
        ref = float(np.median(bars[max(0, b - 8):min(len(bars), b + 16)]))
        off.append(abs((db[b + 8] - db[b]) / (8 * ref) - 1) > tol)
    return float(np.mean(off)) if off else 1.0


def is_loose(ta) -> bool:
    return ta.beat_stability > LOOSE_STABILITY or irregular_share(ta) > LOOSE_IRREGULAR


def brightness(ta, cache: dict) -> float:
    """Median spectral centroid in kHz (cached by fingerprint: it needs the audio)."""
    if ta.fingerprint not in cache:
        import librosa

        y, sr = librosa.load(ta.path, sr=11025, mono=True, duration=240.0)
        cache[ta.fingerprint] = round(float(np.median(librosa.feature.spectral_centroid(y=y, sr=sr))) / 1000, 4)
    return cache[ta.fingerprint]


def features(tracks, ctx, cache_path: Path) -> tuple[np.ndarray, list[str]]:
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}

    def fold(bpm: float) -> float:
        while bpm < 85:
            bpm *= 2
        while bpm >= 170:
            bpm /= 2
        return bpm

    rows = []
    for ta, c in zip(tracks, ctx):
        e = np.asarray(ta.bar_energy_db, float)
        mins = ta.duration / 60
        rows.append([
            fold(ta.bpm),
            math.log10(max(ta.beat_stability, 1e-4)),
            irregular_share(ta),
            float(np.mean(c.vm.bar_activity)),
            len(c.vm.lines) / mins,
            float(np.mean(ta.bar_bass_db) - np.mean(e)),
            float(np.mean(ta.bar_harmonic_db) - np.mean(e)),
            float(np.std(e)),
            brightness(ta, cache),
        ])
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache), encoding="utf-8")
    names = ["bpm", "log_stab", "irregular", "vocal", "lines_pm", "bass", "harm", "dyn", "bright_khz"]
    return np.asarray(rows), names


def kmeans(X: np.ndarray, k: int, seed: int, restarts: int = 20) -> np.ndarray:
    rng = np.random.default_rng(seed)
    Z = (X - X.mean(0)) / (X.std(0) + 1e-9)
    best, best_cost = None, np.inf
    for _ in range(restarts):
        C = [Z[rng.integers(len(Z))]]
        for _ in range(k - 1):           # k-means++ seeding
            d = np.min([np.sum((Z - c) ** 2, 1) for c in C], 0)
            C.append(Z[rng.choice(len(Z), p=d / d.sum())])
        C = np.asarray(C)
        for _ in range(100):
            lab = np.argmin(((Z[:, None] - C[None]) ** 2).sum(-1), 1)
            C2 = np.asarray([Z[lab == j].mean(0) if np.any(lab == j) else C[j] for j in range(k)])
            if np.allclose(C2, C):
                break
            C = C2
        cost = float(((Z - C[lab]) ** 2).sum())
        if cost < best_cost:
            best, best_cost = lab, cost
    # Stable numbering: by mean folded tempo, then vocal density.
    order = sorted(range(k), key=lambda j: (round(X[best == j, 0].mean()), X[best == j, 3].mean()))
    remap = {old: new for new, old in enumerate(order)}
    return np.asarray([remap[j] for j in best])


# --------------------------------------------------------------------------- one planned set

def glide_pct(deck) -> float:
    """Fastest speed change of a deck while it plays: % over any 8 s span."""
    a = np.asarray(deck.anchors, float)
    if len(a) < 3:
        return 0.0
    rate = np.diff(a[:, 0]) / np.maximum(np.diff(a[:, 1]), 1e-6)
    g = 0.5 * (a[1:, 1] + a[:-1, 1])
    sel = (g >= deck.g_start) & (g <= deck.g_end)
    rate, g = rate[sel], g[sel]
    if len(rate) < 2:
        return 0.0
    j = np.searchsorted(g, g + GLIDE_WINDOW_S)
    ok = j < len(g)
    return float(np.max(np.abs(rate[j[ok]] - rate[ok]) / rate[ok]) * 100) if ok.any() else 0.0


# --------------------------------------------------------------------------- verses, one fixed definition

_VERSES: dict[str, tuple[np.ndarray, np.ndarray]] = {}


def verses(ta, vm, hooks) -> tuple[np.ndarray, np.ndarray]:
    """(verse ends, part starts), track seconds, the same for every engine version.
    Structure turns: section starts and the start and end of every hook occurrence. A verse
    ends where the voice pauses a bar or more, or where a line ends at a turn and the next
    starts after it (a pickup up to 1.5 beats early counts as after). A part starts at a verse
    start or at any line starting from 1.5 beats before a turn to one beat after it."""
    if ta.fingerprint in _VERSES:
        return _VERSES[ta.fingerprint]
    from mydj.planner import _section_starts

    bars = set(_section_starts(ta))
    for h in hooks:
        for h0 in (h.start_bar, *h.repeats):
            bars.update((h0, h0 + h.end_bar - h.start_bar))
    db = np.asarray(ta.downbeats, float)
    bt = np.array([db[b] for b in sorted(bars) if 0 <= b < len(db)])
    beat, bar = 60.0 / ta.bpm, 240.0 / ta.bpm
    lines = sorted(vm.lines, key=lambda ln: ln.start)
    ends, starts = [], [lines[0].start] if lines else []
    for k, ln in enumerate(lines):
        if k + 1 == len(lines):
            ends.append(ln.end)
            break
        nxt = lines[k + 1].start
        if nxt - ln.end >= bar or np.any((bt >= ln.end - 0.5 * bar) & (bt <= nxt + 1.5 * beat)):
            ends.append(ln.end)
            starts.append(nxt)
    starts += [ln.start for ln in lines if np.any((ln.start >= bt - 1.5 * beat) & (ln.start <= bt + beat))]
    _VERSES[ta.fingerprint] = (np.asarray(ends), np.unique(np.asarray(starts)))
    return _VERSES[ta.fingerprint]


def verse_faults(p, ta, tb, ca, cb) -> tuple[bool, bool]:
    """(A stops before its verse or hook is done, B's voice comes in partway through one)."""
    from mydj.tricks import next_vox_start

    ends, _ = verses(ta, ca.vm, ca.hooks)
    _, starts = verses(tb, cb.vm, cb.hooks)
    ae = p.a_vox_end
    if p.technique == "lyric_loop":
        t1 = float(ta.downbeats[p.a_start_bar])
        ae = max((ln.end for ln in ca.vm.lines if ln.end <= t1 + 0.15), default=None)
    a_bad = ae is not None and len(ends) and float(np.min(np.abs(ends - ae))) > 0.35
    b_bad = False
    if p.b_vox_on is not None:
        v = next_vox_start(cb.vm, p.b_vox_on - 0.05, tb.duration)
        b_bad = v is not None and len(starts) and float(np.min(np.abs(starts - v))) > 0.4
    return bool(a_bad), bool(b_bad)


def describe_set(mix, tracks, loose, cluster, ctx_of) -> list[dict]:
    from mydj.livemix import junction

    out = []
    for k, tr in enumerate(mix.transitions):
        p = tr.plan
        a, b = mix.decks[tr.a], mix.decks[tr.b]
        J = junction(a.ta, b.ta)
        faults = verse_faults(p, a.ta, b.ta, ctx_of[a.ta.fingerprint], ctx_of[b.ta.fingerprint])             if p.score > -99 else (False, False)
        prev_end = mix.transitions[k - 1].t_end if k > 0 else a.g_start
        out.append({
            "a": a.ta.title, "b": b.ta.title,
            "ca": int(cluster[a.ta.fingerprint]), "cb": int(cluster[b.ta.fingerprint]),
            "tech": p.technique, "flavor": p.flavor, "score": p.score, "entry": p.entry_label,
            "bars": p.length_bars, "seconds": round(tr.t_end - tr.t_start, 2),
            "fallback": p.score <= -99,
            "a_verse_cut": faults[0], "b_mid_verse": faults[1],
            "locked": bool(J["locked"]) and p.score > -99,
            "hold_pct": round(100 * max(abs(J["ra"] - 1), abs(J["rb"] - 1)), 2) if J["locked"] else 0.0,
            "a_play_s": round(tr.t_start - prev_end, 1),
            "loose_sync": p.technique in SYNCED and (loose[a.ta.fingerprint] or loose[b.ta.fingerprint]),
            "glide_a": round(glide_pct(a), 2),
        })
    return out


def plan_pairs(tracks, ctx, n_pairs, rng, loose, cluster):
    ctx_of = {t.fingerprint: c for t, c in zip(tracks, ctx)}
    from mydj.livemix import build_live_mix

    idx = list(range(len(tracks)))
    pairs = set()
    while len(pairs) < min(n_pairs, len(idx) * (len(idx) - 1)):
        i, j = rng.sample(idx, 2)
        pairs.add((i, j))
    res = {m: [] for m in MOODS if m != "auto"}
    for i, j in sorted(pairs):
        for m in res:
            mix = build_live_mix([tracks[i], tracks[j]], [ctx[i], ctx[j]], m)
            res[m] += describe_set(mix, [tracks[i], tracks[j]], loose, cluster, ctx_of)
    return res


def plan_playlists(tracks, ctx, n_lists, size, rng, loose, cluster):
    ctx_of = {t.fingerprint: c for t, c in zip(tracks, ctx)}
    from mydj.livemix import build_live_mix, plan_order

    idx = list(range(len(tracks)))
    lists = [rng.sample(idx, size) for _ in range(n_lists)]
    res = {m: [] for m in MOODS}
    for li, sel in enumerate(lists):
        for m in MOODS:
            tt, cc = [tracks[i] for i in sel], [ctx[i] for i in sel]
            order = plan_order(tt, cc, m, log=lambda *_: None)
            tt, cc = [tt[i] for i in order], [cc[i] for i in order]
            mix = build_live_mix(tt, cc, m)
            rows = describe_set(mix, tt, loose, cluster, ctx_of)
            for r in rows:
                r["list"] = li
            res[m] += rows
    return res, lists


# --------------------------------------------------------------------------- numbers

def summary(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    n = len(rows)
    tech = Counter(r["tech"] for r in rows)
    locked = [r for r in rows if r["locked"]]
    sync = [r for r in rows if r["tech"] in ("blend", "mashup")]
    repeats = sum(1 for x, y in zip(rows, rows[1:]) if x.get("list", -1) == y.get("list", -2) and x["tech"] == y["tech"])
    pt = [r["a_play_s"] for r in rows if "list" in r and r["a_play_s"] > 0]
    p = np.array([c / n for c in tech.values()])
    return {
        "n": n,
        "fallback": round(sum(r["fallback"] for r in rows) / n, 3),
        "mid_verse": round(sum(r["a_verse_cut"] or r["b_mid_verse"] for r in rows) / n, 3),
        "a_verse_cut": round(sum(r["a_verse_cut"] for r in rows) / n, 3),
        "b_mid_verse": round(sum(r["b_mid_verse"] for r in rows) / n, 3),
        "lock": round(len(locked) / n, 3),
        "hold_med_pct": round(float(np.median([r["hold_pct"] for r in locked])), 2) if locked else 0.0,
        "blend_mashup": round(len(sync) / n, 3),
        "blend_s_med": round(float(np.median([r["seconds"] for r in sync])), 1) if sync else 0.0,
        "echo": round((tech["echo_out"] + tech["echo_cut"]) / n, 3),
        "hands": round(sum(tech[h] for h in HANDS) / n, 3),
        "loops": round((tech["loop_roll"] + tech["vocal_over_loop"] + tech["bend"]) / n, 3),
        "bend": round(tech["bend"] / n, 3),
        "fade": round(tech["fade"] / n, 3),
        "lyric_loop": round(tech["lyric_loop"] / n, 3),
        "variety_bits": round(float(-(p * np.log2(p)).sum()), 2),
        "repeat_in_row": repeats,
        "play_min_s": round(min(pt), 1) if pt else None,
        "play_med_s": round(float(np.median(pt)), 1) if pt else None,
        "glide_audible": round(sum(r["glide_a"] > GLIDE_AUDIBLE_PCT for r in rows) / n, 3),
        "glide_max_pct": round(max(r["glide_a"] for r in rows), 2),
        "loose_sync": sum(r["loose_sync"] for r in rows),
        "hook_or_verse_entry": round(sum(r["entry"] in ("hook", "verse") for r in rows) / n, 3),
        "moves": dict(tech.most_common()),
    }


def print_table(title: str, table: dict[str, dict]) -> None:
    cols = ["n", "fallback", "mid_verse", "lock", "hold_med_pct", "blend_mashup", "blend_s_med", "echo",
            "fade", "loops", "bend", "lyric_loop", "hands", "variety_bits", "repeat_in_row", "play_min_s",
            "glide_audible", "loose_sync"]
    short = ["n", "fallbk", "midvrs", "lock", "hold%", "bl+ms", "blend_s", "echo", "fade", "loops", "bend",
             "lyric", "hands", "var", "rep", "minplay", "glide", "loose"]
    print(f"\n{title}")
    print(f"{'':22s}" + "".join(f"{s:>8s}" for s in short))
    for name, s in table.items():
        print(f"{name[:22]:22s}" + "".join(f"{('-' if s.get(c) is None else s.get(c)):>8}" for c in cols))


# --------------------------------------------------------------------------- rendered windows

def free_gb() -> float:
    import subprocess

    r = subprocess.run(["powershell", "-NoProfile", "-c", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"],
                       capture_output=True, text=True)
    try:
        return int(r.stdout.strip()) / 1024 / 1024
    except ValueError:
        return 99.0


def render_checks(tracks, ctx, picks: list[tuple[int, int, str]], out_dir: Path | None,
                  min_free_gb: float = 3.0) -> list[dict]:
    """Render one transition per pick, about 40 s, and measure it (one at a time, each only
    once min_free_gb of RAM is free)."""
    import pyloudnorm  # noqa: F401  (checks the venv has the render stack)
    from scipy.signal import butter, sosfiltfilt

    from mydj import audio
    from mydj.analysis import _beat_tracker
    from mydj.livemix import build_live_mix
    from mydj.render import SR, limit, render_parts
    from mydj.vocals import get_vocal_map

    sys.path.insert(0, str(Path(__file__).parent))
    from check_vocals import evaluate

    lp = butter(4, 150, "low", fs=SR, output="sos")
    res = []
    for i, j, mood in picks:
        while free_gb() < min_free_gb:
            print(f"  waiting for RAM ({free_gb():.1f} GB free)", flush=True)
            time.sleep(30)
        mix = build_live_mix([tracks[i], tracks[j]], [ctx[i], ctx[j]], mood)
        tr = mix.transitions[0]
        w = (max(0.0, tr.t_start - 12), tr.t_end + 28)
        parts = render_parts(mix, w)
        by = {p.deck_index: p for p in parts}
        n0, n1 = int(w[0] * SR), int(w[1] * SR)

        def window(p, echo=True):
            y = np.zeros((2, n1 - n0), np.float32)
            for at, sig in [(p.start, p.instrumental + p.vocals)] + ([p.echo] if echo and p.echo else []):
                a, b = max(at, n0), min(at + sig.shape[1], n1)
                if b > a:
                    y[:, a - n0:b - n0] += sig[:, a - at:b - at]
            return y

        ya, yb = window(by[0]), window(by[1])
        master = limit(ya + yb)
        t = w[0] + np.arange(master.shape[1]) / SR
        # Beat offset where both decks play: B's beats against A's nearest beats.
        off = None
        ov = (tr.t_start + 0.5, tr.t_end - 0.5)
        if tr.plan.technique in SYNCED and ov[1] - ov[0] > 3:
            bt = _beat_tracker()
            ba = np.asarray(bt(ya.mean(0), SR)[0]) + w[0]
            bb = np.asarray(bt(yb.mean(0), SR)[0]) + w[0]
            kb = bb[(bb > ov[0]) & (bb < ov[1])]
            if len(kb) >= 4 and len(ba):
                d = np.array([ba[np.argmin(np.abs(ba - x))] - x for x in kb])
                off = round(float(np.median(np.abs(d))) * 1000, 1)
        # Bass overlap: both low bands within 12 dB of their own loud level at once.
        def low_db(y):
            lo = sosfiltfilt(lp, y.mean(0))
            hop = int(0.05 * SR)
            n = len(lo) // hop
            r = 20 * np.log10(np.sqrt(np.mean(lo[:n * hop].reshape(n, hop) ** 2, 1)) + 1e-9)
            return r, r > np.percentile(r, 90) - 12
        la, ma = low_db(ya)
        lb, mb = low_db(yb)
        bass_both = round(float(np.sum(ma & mb)) * 0.05, 2)
        # Clicks: master sample jumps that neither deck explains.
        dm = np.abs(np.diff(master, axis=1)).max(0)
        own = np.abs(np.diff(ya, axis=1)).max(0) + np.abs(np.diff(yb, axis=1)).max(0)
        clicks = int(np.sum(dm > own + 0.05))
        # Dead air: the quietest 300 ms of the master around the handover, against the median
        # level of the 10 s before it (a DJ mix never dips; the user hears 50 ms dips).
        hop = int(0.05 * SR)
        mm = master.mean(0)
        nh = len(mm) // hop
        pw = np.mean(mm[:nh * hop].reshape(nh, hop) ** 2, 1)
        # Power, not decibels, is averaged over the 300 ms: one silent 50 ms gap between two
        # words is not dead air.
        sm = 10 * np.log10(np.convolve(pw, np.ones(6) / 6, mode="same") + 1e-12)
        th = w[0] + (np.arange(nh) + 0.5) * hop / SR
        ref_m = (th > tr.t_start - 10) & (th < tr.t_start - 0.5)
        ref = sm[ref_m]
        win = (th > tr.t_start - 0.5) & (th < tr.t_end + 2.0)
        # Relative to the song's own quietest 300 ms in those 10 s: a quiet moment the song
        # itself has is not something the transition did.
        dip = round(float(min(0.0, sm[win].min() - ref.min())), 1) if ref.size and win.any() else None
        dip_abs = round(float(sm[win].min() - np.median(ref)), 1) if ref.size and win.any() else None
        # The bang: B's first 150 ms after its drop against B's own level over the next 8 s.
        t_drop = tr.plan.extra.get("t_drop")
        bang_db = None
        if t_drop is not None and tr.plan.extra.get("bang"):
            b_rms = 20 * np.log10(np.sqrt(np.mean(yb.mean(0)[:nh * hop].reshape(nh, hop) ** 2, 1)) + 1e-9)
            hit = b_rms[(th >= t_drop) & (th < t_drop + 0.15)]
            body = b_rms[(th >= t_drop) & (th < t_drop + 8)]
            if hit.size and body.size:
                bang_db = round(float(hit.max() - np.percentile(body, 90)), 1)
        vm = {0: get_vocal_map(tracks[i].path, tracks[i]), 1: get_vocal_map(tracks[j].path, tracks[j])}
        v = evaluate(parts, mix.transitions, vm)[0]
        row = {"a": tracks[i].title, "b": tracks[j].title, "mood": mood, "tech": tr.plan.technique,
               "flavor": tr.plan.flavor, "beat_off_ms": off, "bass_both_s": bass_both, "clicks": clicks,
               "vocal_overlap_s": round(v["overlap_s"], 2), "a_cut_s": round(v["a_cut_mid_line_s"], 2),
               "b_enter_s": round(v["b_enter_mid_line_s"], 2), "dip_db": dip, "dip_abs_db": dip_abs, "bang_db": bang_db,
               "seams": [round(lp.seam, 2) for d in mix.decks for lp in d.loops if lp.seam is not None]}
        print("  " + json.dumps(row, ensure_ascii=False), flush=True)
        res.append(row)
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            f = int(0.3 * SR)
            r = np.linspace(0, 1, f, dtype=np.float32)
            master[:, :f] *= r
            master[:, -f:] *= r[::-1]
            audio.save_wav(out_dir / f"{len(res):02d}_{tr.plan.technique}.wav", master)
        del parts, by, ya, yb, master, t
    return res


def pick_renders(pair_rows: dict, tracks, n: int, rng, moods=("normal",)) -> list[tuple[int, int, str]]:
    """Spread renders over moves and groups: one per (technique, cluster of A) where possible."""
    title = {t.title: k for k, t in enumerate(tracks)}
    seen, picks = set(), []
    rows = [dict(r, mood=m) for m in moods for r in pair_rows[m] if not r["fallback"]]
    rng.shuffle(rows)
    for r in rows:
        key = (r["tech"], r["ca"])
        if key in seen:
            continue
        seen.add(key)
        picks.append((title[r["a"]], title[r["b"]], r["mood"]))
        if len(picks) >= n:
            break
    return picks


# --------------------------------------------------------------------------- main

def main(argv=None) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Score the mixing engine on many planned transitions.")
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--pairs", type=int, default=240)
    ap.add_argument("--playlists", type=int, default=10)
    ap.add_argument("--size", type=int, default=8)
    ap.add_argument("--clusters", type=int, default=6)
    ap.add_argument("--render", type=int, default=0, help="short rendered windows to measure (heavy)")
    ap.add_argument("--render-dir", default=None, help="also save the rendered windows here")
    ap.add_argument("--names", default=None, help="JSON {cluster number: name}")
    ap.add_argument("--out", default=None, help="write every row and summary here (JSON)")
    ap.add_argument("--features-cache", default=None)
    args = ap.parse_args(argv)

    t0 = time.time()
    tracks, ctx, skipped = load_songs(args.folders)
    print(f"{len(tracks)} songs ready, {len(skipped)} not analysed yet (skipped)")
    from mydj.stems import stems_dir

    fc = Path(args.features_cache) if args.features_cache else stems_dir().parent / "eval_features.json"
    X, fnames = features(tracks, ctx, fc)
    lab = kmeans(X, args.clusters, args.seed)
    names = json.loads(Path(args.names).read_text(encoding="utf-8")) if args.names else {}
    cname = {j: f"{j} {names.get(str(j), '')}".strip() for j in range(args.clusters)}
    cluster = {t.fingerprint: int(l) for t, l in zip(tracks, lab)}
    loose = {t.fingerprint: is_loose(t) for t in tracks}
    print(f"\nGroups ({', '.join(fnames)}):")
    for j in range(args.clusters):
        sel = lab == j
        m = X[sel].mean(0)
        print(f"  {cname[j]}: {sel.sum()} songs, " + " ".join(f"{k}={v:.2f}" for k, v in zip(fnames, m))
              + f", loose grid {sum(loose[t.fingerprint] for t, s in zip(tracks, sel) if s)}")
        print("     " + " | ".join(t.title[:28] for t, s in zip(tracks, sel) if s))

    rng = random.Random(args.seed)
    pairs = plan_pairs(tracks, ctx, args.pairs, rng, loose, cluster)
    lists, chosen = plan_playlists(tracks, ctx, args.playlists, args.size, rng, loose, cluster)
    print(f"\nplanned in {time.time() - t0:.0f}s")

    out = {"songs": len(tracks), "clusters": {t.title: int(cluster[t.fingerprint]) for t in tracks},
           "loose": [t.title for t in tracks if loose[t.fingerprint]], "summary": {}}
    for kind, res in (("pairs", pairs), ("playlists", lists)):
        table = {m: summary(rows) for m, rows in res.items()}
        print_table(f"{kind}: per mood", table)
        out["summary"][kind] = table
    allrows = [r for rows in list(pairs.values()) + list(lists.values()) for r in rows]
    by_c = {cname[j]: summary([r for r in allrows if r["ca"] == j]) for j in range(args.clusters)}
    print_table("all transitions: per group of the outgoing song", by_c)
    out["summary"]["clusters"] = by_c
    for m in MOODS:
        print(f"  moves {m}: {out['summary']['playlists'][m].get('moves')}")

    if args.render:
        print(f"\nrendering {args.render} short windows")
        picks = pick_renders(pairs, tracks, args.render, rng, moods=("normal", "hype", "chill"))
        rr = render_checks(tracks, ctx, picks, Path(args.render_dir) if args.render_dir else None)
        out["renders"] = rr
        offs = [r["beat_off_ms"] for r in rr if r["beat_off_ms"] is not None]
        print(f"render checks: beat offset median {np.median(offs) if offs else '-'} ms, "
              f"vocal overlap total {sum(r['vocal_overlap_s'] for r in rr):.2f}s, "
              f"mid-line {sum((r['a_cut_s'] > 0.4) + (r['b_enter_s'] > 0.4) for r in rr)}, "
              f"clicks {sum(r['clicks'] for r in rr)}, bass both {sum(r['bass_both_s'] for r in rr):.1f}s")
    if args.out:
        out["pairs"], out["playlists"] = pairs, lists
        Path(args.out).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
