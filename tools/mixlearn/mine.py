"""Step 3 of learning from real DJ mixes: download each mix, measure it, delete the audio.

For every vetted mix: download a low bitrate audio stream into its own folder, decode it to
11 kHz mono, delete the download, then measure:
  - each track's played tempo, key (MyDJ's own key profiles), loudness, bass share, brightness
  - where each track hands over to the next: chapters from the video when it has a timestamped
    tracklist (refined to the nearest change in the music), otherwise a novelty curve
  - each transition: how long the two songs overlap, what the EQ does (bass dip, high-pass,
    low-pass, level dip), whether the last bars loop, and the energy step into the next song;
    from that a move class that maps onto MyDJ's own moves
Only these numbers are kept (%LOCALAPPDATA%/MyDJ/mixlearn/mixes/<id>.json). No audio stays.

    .venv/Scripts/python.exe -I tools/mixlearn/mine.py [--workers 4] [--limit N] [--list vetted.jsonl]

Limits, stated plainly: tempo and key are the PLAYED ones (a DJ may have pitched a track a few
percent), boundaries without chapters are a guess, and the move class is read from the mixed
audio, not from the DJ's hands.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))
from common import ROOT, progress  # noqa: E402

SR = 11025                         # feature rate
SR_IN = 22050                      # decode rate: the beat tracker and MyDJ's key detector read this
HOP = 512
FPS = SR / HOP                     # about 21.5 frames a second
NFFT = 2048
WIN_S = 2.0                        # descriptor step
MAX_ANALYSE_S = 75 * 60            # longest stretch of one mix that is analysed
FAMILY = {"house": "club", "afro_house": "club", "techno": "club", "edm": "club", "dnb": "club", "amapiano": "club",
          "dance": "club", "hip_hop": "rap", "turkish_rap": "rap", "rnb": "rap", "pop": "pop", "latin": "pop",
          "turkish": "folk", "greek": "folk", "chill": "chill"}


# ----------------------------------------------------------------------------- audio in

def fetch(vid: str, work: Path) -> np.ndarray:
    work.mkdir(parents=True, exist_ok=True)
    url = vid if vid.startswith("http") else f"https://www.youtube.com/watch?v={vid}"
    r = subprocess.run(["yt-dlp", "-f", "249/250/251/140/http_mp3_1_0/bestaudio", "--no-playlist", "--no-warnings", "-q",
                        "-o", str(work / "a.%(ext)s"), url], capture_output=True, text=True, timeout=1800)
    # The finished file: not a .part, not yt-dlp's .temp left from a fix-up of streamed audio.
    files = sorted((p for p in work.iterdir() if p.name.startswith("a.") and not p.name.endswith(".part")
                    and ".temp." not in p.name and p.suffix != ".f32"), key=lambda p: -p.stat().st_size)
    if r.returncode or not files:
        raise RuntimeError(f"download failed: {r.stderr.strip()[-300:]}")
    # Decode to a raw file and read it once (a pipe held two copies in memory), first 75 minutes only:
    # a 3-hour mix at 22 kHz is about 1 GB of samples, and five of those ran a 16 GB PC out of memory.
    raw = work / "a.f32"
    dec = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(files[0]), "-t", str(MAX_ANALYSE_S), "-ac", "1",
                          "-ar", str(SR_IN), "-f", "f32le", str(raw)], capture_output=True, timeout=1800)
    try:
        if dec.returncode:
            raise RuntimeError("decode failed")
        return np.fromfile(raw, dtype=np.float32)
    finally:
        shutil.rmtree(work, ignore_errors=True)        # the audio is gone before analysis starts


# ----------------------------------------------------------------------------- frame features

def frames(y: np.ndarray) -> dict[str, np.ndarray]:
    """Per-frame descriptors, computed in 2-minute chunks to keep memory small."""
    import librosa

    freqs = librosa.fft_frequencies(sr=SR, n_fft=NFFT)
    low = (freqs >= 30) & (freqs < 150)
    mid = (freqs >= 150) & (freqs < 2000)
    high = freqs >= 2000
    # Chroma from STFT bins between C3 and about 4 kHz (kick and sub carry no key).
    cbins = (freqs >= 130) & (freqs <= 4200)
    pcs = (np.round(12 * np.log2(freqs[cbins] / 261.63)) % 12).astype(int)
    cmap = np.zeros((12, int(cbins.sum())))
    cmap[pcs, np.arange(len(pcs))] = 1.0
    melfb = librosa.filters.mel(sr=SR, n_fft=NFFT, n_mels=40)
    out = {k: [] for k in ("low", "mid", "high", "tot", "cent", "chroma", "mfcc", "flux")}
    chunk = 120 * SR
    prev_mel = None
    for s0 in range(0, len(y), chunk):
        seg = y[s0:s0 + chunk + NFFT]
        if len(seg) < NFFT:
            break
        S = np.abs(librosa.stft(seg, n_fft=NFFT, hop_length=HOP, center=False)) ** 2
        n = min(S.shape[1], int(np.ceil(min(chunk, len(y) - s0) / HOP)))
        S = S[:, :n]
        db = lambda m: 10 * np.log10(S[m].sum(axis=0) + 1e-10)  # noqa: E731
        out["low"].append(db(low))
        out["mid"].append(db(mid))
        out["high"].append(db(high))
        out["tot"].append(10 * np.log10(S.sum(axis=0) + 1e-10))
        out["cent"].append((freqs[:, None] * S).sum(axis=0) / (S.sum(axis=0) + 1e-10))
        out["chroma"].append(cmap @ np.sqrt(S[cbins]))
        mel = np.log(melfb @ S + 1e-8)
        out["mfcc"].append(librosa.feature.mfcc(S=mel, n_mfcc=13))
        d = np.diff(mel, axis=1, prepend=mel[:, :1] if prev_mel is None else prev_mel[:, -1:])
        out["flux"].append(np.maximum(d, 0).mean(axis=0))
        prev_mel = mel
    return {k: np.concatenate(v, axis=-1) for k, v in out.items()}


def windows(F: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Descriptors every WIN_S seconds (means over the step)."""
    step = int(round(WIN_S * FPS))
    n = F["tot"].shape[0] // step

    def agg(x: np.ndarray) -> np.ndarray:
        x = x[..., : n * step]
        return x.reshape(*x.shape[:-1], n, step).mean(axis=-1)

    return {k: agg(v) for k, v in F.items()}


def tempo_of(flux: np.ndarray) -> float:
    """Tempo from the onset curve's autocorrelation, 70-180 BPM, mild preference near 120."""
    x = flux - flux.mean()
    if len(x) < FPS * 6 or x.std() < 1e-9:
        return 0.0
    ac = np.correlate(x, x, mode="full")[len(x) - 1:]
    lags = np.arange(len(ac))
    bpm = 60.0 * FPS / np.maximum(lags, 1)
    ok = (bpm >= 70) & (bpm <= 180)
    w = np.exp(-0.5 * (np.log2(bpm / 120.0) / 0.9) ** 2)
    score = np.where(ok, ac * w, -np.inf)
    k = int(np.argmax(score))
    # Refine with a parabola through the peak.
    if 1 <= k < len(ac) - 1:
        a, b, c = ac[k - 1], ac[k], ac[k + 1]
        den = a - 2 * b + c
        k = k + (0.5 * (a - c) / den if den else 0.0)
    return float(60.0 * FPS / k)


_BT = None


def beats_of(y22: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Beats and downbeats over the whole mix with MyDJ's own neural beat tracker (beat_this)."""
    global _BT
    if _BT is None:
        import torch
        from beat_this.inference import Audio2Beats
        _BT = Audio2Beats(checkpoint_path="final0", device="cuda" if torch.cuda.is_available() else "cpu", dbn=False)
    # In 8-minute pieces with 15 s either side (a whole mix at once needs over 2 GB of GPU memory,
    # and three workers share one 6 GB card); each piece keeps only the beats of its own stretch.
    piece, pad = 480 * SR_IN, 15 * SR_IN
    bs, ds = [], []
    for s0 in range(0, len(y22), piece):
        lo = max(0, s0 - pad)
        b, d = _BT(y22[lo:min(len(y22), s0 + piece + pad)], SR_IN)
        t0, t1, off = s0 / SR_IN, (s0 + piece) / SR_IN, lo / SR_IN
        b, d = np.asarray(b, float) + off, np.asarray(d, float) + off
        bs.append(b[(b >= t0) & (b < t1)])
        ds.append(d[(d >= t0) & (d < t1)])
    return np.concatenate(bs), np.concatenate(ds)


def bpm_between(beats: np.ndarray, s: float, e: float) -> float:
    """Tempo over [s, e] from a straight-line fit of beat times (robust to the 20 ms frame grid)."""
    sel = beats[(beats >= s) & (beats <= e)]
    if len(sel) < 16:
        return 0.0
    ib = np.diff(sel)
    med = np.median(ib)
    keep = np.abs(ib - med) < 0.25 * med          # skip breaks and tracking slips
    if keep.sum() < 12:
        return 0.0
    return float(60.0 / ib[keep].mean())


def key_of(chroma: np.ndarray) -> tuple[int, str, float]:
    from mydj.keys import _scores

    w = chroma.sum(axis=0)
    prof = (chroma * w).sum(axis=1)
    if prof.sum() <= 0:
        return 0, "major", 0.0
    sc = _scores(prof)
    o = np.argsort(sc)[::-1]
    return int(o[0]) % 12, ("major" if o[0] < 12 else "minor"), float(sc[o[0]] - sc[o[1]])


# ----------------------------------------------------------------------------- boundaries

def novelty(W: dict[str, np.ndarray], half: int = 12) -> np.ndarray:
    X = np.vstack([W["mfcc"], 3 * W["chroma"] / (W["chroma"].sum(axis=0, keepdims=True) + 1e-9)])
    X = (X - X.mean(axis=1, keepdims=True)) / (X.std(axis=1, keepdims=True) + 1e-9)
    n = X.shape[1]
    nov = np.zeros(n)
    for i in range(half, n - half):
        a = X[:, i - half:i].mean(axis=1)
        b = X[:, i:i + half].mean(axis=1)
        nov[i] = np.linalg.norm(a - b)
    return nov


def detect_bounds(nov: np.ndarray, duration: float, min_gap_s: float = 60.0) -> list[float]:
    from scipy.signal import find_peaks

    gap = int(min_gap_s / WIN_S)
    h = np.median(nov) + 0.8 * nov.std()
    pk, _ = find_peaks(nov, distance=gap, height=h)
    return [float(p * WIN_S) for p in pk if 45 < p * WIN_S < duration - 45]


def refine(t: float, nov: np.ndarray, span: float = 16.0) -> float:
    i0, i1 = int(max(0, (t - span) / WIN_S)), int(min(len(nov), (t + span) / WIN_S + 1))
    if i1 <= i0:
        return t
    return float((i0 + int(np.argmax(nov[i0:i1]))) * WIN_S)


def chapter_bounds(ch: list[dict], duration: float) -> list[float] | None:
    ts = sorted(c["start"] for c in ch if c.get("start") is not None)
    ts = [t for t in ts if 30 < t < duration - 30]
    if len(ts) < 4:
        return None
    gaps = np.diff([0.0] + ts + [duration])
    if np.median(gaps) < 50 or np.median(gaps) > 600:
        return None                     # not a per-track tracklist (sections of a long set)
    return ts


# ----------------------------------------------------------------------------- one transition

def _db_mean(x: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(10 ** (x / 10)) + 1e-12))


def transition(F: dict[str, np.ndarray], W: dict[str, np.ndarray], b: float, lo: float, hi: float,
               downbeats: np.ndarray | None = None) -> dict | None:
    """Measure the handover around boundary b; lo/hi are the neighbouring boundaries."""
    a0, a1 = max(lo + 10, b - 75), b - 25
    b0, b1 = b + 25, min(hi - 10, b + 75)
    if a1 - a0 < 16 or b1 - b0 < 16:
        return None
    wi = lambda t: int(t / WIN_S)  # noqa: E731
    X = np.vstack([W["mfcc"], 3 * W["chroma"] / (W["chroma"].sum(axis=0, keepdims=True) + 1e-9)])
    X = (X - X.mean(axis=1, keepdims=True)) / (X.std(axis=1, keepdims=True) + 1e-9)
    ca, cb = X[:, wi(a0):wi(a1)].mean(axis=1), X[:, wi(b0):wi(b1)].mean(axis=1)
    d = cb - ca
    if float(d @ d) < 1e-6:
        return None
    r0, r1 = wi(b - 40), wi(b + 40)
    tt = ((X[:, r0:r1] - ca[:, None]).T @ d) / float(d @ d)
    from scipy.ndimage import median_filter
    tt = median_filter(tt, size=5, mode="nearest")
    ts = (r0 + np.arange(len(tt))) * WIN_S
    # The switch: where the music crosses half way from A to B, nearest the boundary.
    cross = np.where((tt[:-1] < 0.5) & (tt[1:] >= 0.5))[0]
    if not len(cross):
        return None
    mid_i = int(cross[np.argmin(np.abs(ts[cross] - b))])
    sw = float(ts[mid_i] + WIN_S / 2)
    # Overlap: from the last moment still clearly A (< 0.2) to the first clearly B (> 0.8).
    pre_i = np.where(tt[: mid_i + 1] < 0.2)[0]
    post_i = np.where(tt[mid_i:] > 0.8)[0]
    z0 = ts[pre_i[-1]] + WIN_S if len(pre_i) else ts[0]
    z1 = ts[mid_i + post_i[0]] if len(post_i) else ts[-1]
    length = float(np.clip(z1 - z0, 0, 80))

    fi = lambda t: int(t * FPS)  # noqa: E731
    sm = lambda x: np.convolve(x, np.ones(11) / 11, mode="same")  # noqa: E731
    lvl = {k: F[k] for k in ("low", "mid", "high", "tot")}
    A = {k: _db_mean(v[fi(a0):fi(a1)]) for k, v in lvl.items()}
    B = {k: _db_mean(v[fi(b0):fi(b1)]) for k, v in lvl.items()}
    zs, ze = fi(min(z0, sw - 2) - 4), fi(max(z1, sw + 2) + 4)
    Z = {k: sm(v[zs:ze]) for k, v in lvl.items()}
    if any(len(v) < 20 for v in Z.values()):
        return None
    ref = {k: min(A[k], B[k]) for k in lvl}
    dip = ref["tot"] - float(np.percentile(Z["tot"], 5))
    low_dip = ref["low"] - float(np.percentile(Z["low"], 5))
    # The 8 s before the switch: does A lose its bass (high-pass) or its top (low-pass)?
    p0, p1 = fi(sw - 10), fi(sw - 1)
    pre = {k: sm(v[p0:p1]) for k, v in lvl.items()}
    hp = lp = fades = False
    if len(pre["low"]) > 40:
        # A fades: its level sinks over the bars before the switch (not one gap at a cut).
        fades = (A["tot"] - float(np.percentile(pre["tot"], 10)) >= 6
                 and A["tot"] - float(np.median(pre["tot"])) >= 3)
        dl = A["low"] - float(np.percentile(pre["low"], 10))
        dh = A["high"] - float(np.percentile(pre["high"], 10))
        dm = A["mid"] - float(np.percentile(pre["mid"], 10))
        hp = dl >= 8 and dh <= 4 and dm <= 6
        lp = dh >= 8 and dl <= 4
    # Loop: the last bars before the switch repeat almost exactly at a one-bar lag.
    bpm_a = tempo_of(F["flux"][fi(a0):fi(a1)])
    on_bar = None
    if downbeats is not None and len(downbeats) > 8:
        near = downbeats[(downbeats > sw - 20) & (downbeats < sw + 20)]
        if len(near) >= 4:
            bar_s = float(np.median(np.diff(near)))
            bpm_a = 240.0 / bar_s if bar_s > 0 else bpm_a
            # Where the bass changes hands: the steepest rise of B's low end, near the switch.
            lo_s = sm(F["low"][fi(sw - 8):fi(sw + 8)])
            if len(lo_s) > 30:
                t_swap = sw - 8 + float(np.argmax(np.abs(np.gradient(lo_s)))) / FPS
                k = int(np.argmin(np.abs(near - t_swap)))
                on_bar = bool(abs(near[k] - t_swap) < 0.2 * bar_s)
    loop = False
    if bpm_a:
        bar = 4 * 60 / bpm_a
        lag = fi(bar)
        seg = F["chroma"][:, fi(sw - 3 * bar - 1):fi(sw - 1)]
        ref_seg = F["chroma"][:, fi(a0):fi(a0 + 3 * bar)]

        def bar_sim(s: np.ndarray) -> float:
            if s.shape[1] <= lag + 10:
                return 0.0
            u, v = s[:, :-lag].ravel(), s[:, lag:].ravel()
            return float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-9))

        s_end, s_ref = bar_sim(seg), bar_sim(ref_seg)
        loop = s_end > 0.985 and s_end - s_ref > 0.03
    e_before = _db_mean(F["tot"][fi(sw - 8):fi(sw - 1)])
    e_after = _db_mean(F["tot"][fi(sw + 1):fi(sw + 8)])
    jump = e_after - e_before
    if length <= 4:
        cls = "loop_drop" if loop else "drop_swap" if jump >= 3 else "cut"
    elif loop:
        cls = "loop"
    elif hp:
        cls = "filter_out"
    elif lp or fades:
        cls = "ease"
    elif low_dip >= 5:
        cls = "bass_swap"
    elif length >= 16:
        cls = "blend"
    else:
        cls = "short_blend"
    return {"t": round(sw, 1), "len": round(length, 1), "cls": cls, "dip": round(dip, 1), "low_dip": round(low_dip, 1),
            "hp": hp, "lp": lp, "fades": fades, "loop": loop, "on_bar": on_bar, "jump": round(jump, 1), "e_a": round(A["tot"], 1), "e_b": round(B["tot"], 1)}


# ----------------------------------------------------------------------------- one mix

def analyse(y: np.ndarray, meta: dict) -> dict:
    from scipy.signal import resample_poly

    from mydj.compat import key_relation, tempo_gap
    from mydj.keys import camelot, detect_key

    dur = len(y) / SR_IN
    beats, downbeats = beats_of(y)
    F = frames(resample_poly(y, 1, 2).astype(np.float32))
    W = windows(F)
    nov = novelty(W)
    cb = chapter_bounds(meta.get("chapters") or [], dur)
    # Club and chill DJs ride a track for minutes; rap, pop and folk DJs change every one to two.
    fam = FAMILY.get(meta["genre"], "club")
    auto = detect_bounds(nov, dur, 100.0 if fam in ("club", "chill") else 45.0)
    if cb:
        bounds, src = [refine(t, nov) for t in cb], "chapters"
        # How well the novelty guess finds the chapter lines (checks the guess on unchaptered mixes).
        hit = sum(any(abs(t - a) <= 20 for a in auto) for t in cb)
        check = {"chapters": len(cb), "auto": len(auto), "found": hit}
    else:
        bounds, src, check = auto, "novelty", None
    bounds = sorted(set(round(t, 1) for t in bounds))
    edges = [0.0] + bounds + [dur]
    fi = lambda t: int(t * FPS)  # noqa: E731
    tracks = []
    for k in range(len(edges) - 1):
        s, e = edges[k], edges[k + 1]
        cs, ce = s + min(20, (e - s) * 0.15), e - min(20, (e - s) * 0.15)
        sl = slice(fi(cs), fi(ce))
        mid = 0.5 * (cs + ce)
        ks, ke = max(cs, mid - 45), min(ce, mid + 45)
        pc, mode, conf = detect_key(y[int(ks * SR_IN):int(ke * SR_IN)], SR_IN)
        tracks.append({"start": round(s, 1), "end": round(e, 1), "bpm": round(bpm_between(beats, cs, ce), 2),
                       "pc": pc, "mode": mode, "key_conf": round(conf, 3), "camelot": "%d%s" % camelot(pc, mode),
                       "e": round(_db_mean(F["tot"][sl]), 2), "low": round(_db_mean(F["low"][sl]) - _db_mean(F["tot"][sl]), 2),
                       "cent": round(float(np.median(F["cent"][sl])), 1),
                       "timbre": [round(float(v), 3) for v in F["mfcc"][:, sl].mean(axis=1)]})

    class T:  # what compat.key_relation reads
        def __init__(self, t):
            self.camelot, self.key_confidence = camelot(t["pc"], t["mode"]), t["key_conf"]

    del y
    trans = []
    for k, b in enumerate(bounds):
        tr = transition(F, W, b, edges[k], edges[k + 2], downbeats)
        if tr is None:
            continue
        ta, tb = tracks[k], tracks[k + 1]
        rel, steps = key_relation(T(ta), T(tb))
        gap, kk = tempo_gap(ta["bpm"], tb["bpm"]) if ta["bpm"] and tb["bpm"] else (None, 1.0)
        tr.update({"i": k, "key_rel": rel, "key_steps": steps, "tempo_gap": None if gap is None else round(gap, 4),
                   "tempo_k": kk, "bpm_a": ta["bpm"], "bpm_b": tb["bpm"], "play_a": round(ta["end"] - ta["start"], 1)})
        trans.append(tr)
    return {"id": meta["id"], "genre": meta["genre"], "family": FAMILY.get(meta["genre"], "club"),
            "title": meta.get("title", ""), "duration": round(dur, 1), "bounds": src, "check": check,
            "tracks": tracks, "transitions": trans}


def out_path(vid: str) -> Path:
    """Where a mix's numbers are saved; long ids are cut and given a hash (Windows path limit)."""
    import hashlib
    name = vid if len(vid) <= 80 else vid[:60] + "_" + hashlib.sha1(vid.encode("utf-8")).hexdigest()[:10]
    return ROOT / "mixes" / f"{name}.json"


def run_one(meta: dict) -> tuple[str, str]:
    out = out_path(meta["id"])
    if out.exists():
        return meta["id"], "cached"
    t0 = time.time()
    try:
        # A short folder name: some Mixcloud ids are long percent-encoded titles that pass the
        # 260-character Windows path limit once yt-dlp adds its fragment names.
        import hashlib
        work = ROOT / "dl" / hashlib.sha1(meta["id"].encode("utf-8")).hexdigest()[:12]
        y = fetch(meta.get("url") or meta["id"], work)
        res = analyse(y, meta)
        res["seconds"] = round(time.time() - t0, 1)
        out.write_text(json.dumps(res), encoding="utf-8")
        return meta["id"], f"{len(res['tracks'])} tracks, {len(res['transitions'])} transitions ({res['bounds']})"
    except Exception as e:  # noqa: BLE001 - one bad mix never stops the job
        (ROOT / "errors.log").open("a", encoding="utf-8").write(f"{meta['id']}: {e}\n{traceback.format_exc()}\n")
        import hashlib
        shutil.rmtree(ROOT / "dl" / meta["id"], ignore_errors=True)
        shutil.rmtree(ROOT / "dl" / hashlib.sha1(meta["id"].encode("utf-8")).hexdigest()[:12], ignore_errors=True)
        return meta["id"], f"failed: {str(e)[:80]}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--list", default=str(ROOT / "vetted.jsonl"))
    ap.add_argument("--reverse", action="store_true", help="work the list from the end (a second miner)")
    ap.add_argument("--stage", default="mine", help="progress stage name (a second miner uses its own)")
    args = ap.parse_args()
    (ROOT / "mixes").mkdir(parents=True, exist_ok=True)
    metas = [json.loads(ln) for ln in Path(args.list).read_text(encoding="utf-8").splitlines() if ln.strip()]
    if args.limit:
        metas = metas[: args.limit]
    if args.reverse:
        metas = metas[::-1]
    with progress("mine: mixes", len(metas), stage=args.stage) as bar, ProcessPoolExecutor(args.workers) as ex:
        futs = [ex.submit(run_one, m) for m in metas]
        for f in as_completed(futs):
            vid, msg = f.result()
            bar.step(note=f"{vid}: {msg}")
            print(f"\n{vid}: {msg}", flush=True)


if __name__ == "__main__":
    main()
