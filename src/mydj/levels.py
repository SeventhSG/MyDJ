"""How loud each bar of a song is without its voice.

A bar that is loud only because someone is rapping or singing over a near-silent beat must not
be looped as a beat, mashed under another voice, or relied on to carry a handover: once the
voice is held back, nothing is left. The planner checks these levels before it picks such a move.

Levels are in dB against the song's loudest bar of the full mix (the same reference as
TrackAnalysis.bar_energy_db), one value per bar. They are computed once from the song and its
cached vocal stem and stored next to the stem, named by the song's fingerprint.
"""
from __future__ import annotations

import numpy as np

_memo: dict[str, np.ndarray] = {}


def _path(fp: str):
    from .stems import stems_dir
    return stems_dir() / f"{fp}_instbars.npy"


def inst_bars(ta) -> np.ndarray | None:
    """Per-bar instrumental level of a song (dB, see module doc), or None if it has no stem yet."""
    v = _levels(ta)
    return None if v is None else v[0]


def inst_floor(ta) -> np.ndarray | None:
    """Per-bar level of the quietest half beat of each bar, without the voice (dB, same reference).
    A bar with a beat stop in it (half a bar of silence) has a loud average but a low floor:
    looped, it plays a hole over and over."""
    v = _levels(ta)
    return None if v is None else v[1]


def _levels(ta) -> np.ndarray | None:
    fp = ta.fingerprint
    if fp in _memo:
        return _memo[fp]
    f = _path(fp)
    n = max(0, len(ta.downbeats) - 1)
    if f.exists():
        try:
            v = np.load(f)
            if v.ndim == 2 and v.shape == (2, n):
                _memo[fp] = v
                return v
        except (OSError, ValueError):
            pass
    try:
        v = _compute(ta)
    except Exception:  # noqa: BLE001  (no stem, unreadable file: the planner goes without)
        return None
    tmp = f.with_name(f.stem + ".tmp.npy")
    np.save(tmp, v)
    tmp.replace(f)
    _memo[fp] = v
    return v


def _compute(ta) -> np.ndarray:
    import soundfile as sf

    from . import audio, stems

    vp = stems.vocals_path(ta.path)
    if not vp.exists():
        raise FileNotFoundError(vp)
    x = audio.load(ta.path)
    v, sr = sf.read(str(vp), dtype="float32", always_2d=True)
    v = v.T[:, :x.shape[1]]
    if v.shape[1] < x.shape[1]:
        v = np.pad(v, ((0, 0), (0, x.shape[1] - v.shape[1])))
    full = x.mean(0)
    inst = (x - v).mean(0)
    db = np.asarray(ta.downbeats, float)
    idx = np.clip((db * audio.SR).astype(int), 0, len(full))
    pf = np.array([np.mean(full[a:b] ** 2) if b > a else 0.0 for a, b in zip(idx[:-1], idx[1:])])
    pi = np.array([np.mean(inst[a:b] ** 2) if b > a else 0.0 for a, b in zip(idx[:-1], idx[1:])])

    def floor(a: int, b: int) -> float:
        q = (b - a) // 8          # half a beat: a short stop still shows
        return min(float(np.mean(inst[a + k * q:a + (k + 1) * q] ** 2)) for k in range(8)) if q > 0 else 0.0

    pq = np.array([floor(a, b) for a, b in zip(idx[:-1], idx[1:])])
    ref = max(float(pf.max()) if len(pf) else 0.0, 1e-12)
    return np.stack([10 * np.log10(pi / ref + 1e-12), 10 * np.log10(pq / ref + 1e-12)]).astype(np.float32)


def quiet(lv: np.ndarray | None, bars, below: float = -14.0) -> bool:
    """True if any of the given bars has its beat this far below the song's loudest bar.
    Unknown levels (no stem yet) are never called quiet."""
    if lv is None:
        return False
    ix = [int(k) for k in bars if 0 <= int(k) < len(lv)]
    return bool(ix) and float(np.min(lv[ix])) < below


_span_memo: dict[str, tuple[float, float]] = {}


def audible_span(ta) -> tuple[float, float]:
    """(first, last) moment in track seconds where the song is within 20 dB of its usual loud
    level (the 90th percentile of its 50 ms levels). A song that ends in silence or a long fade still has bar lines there; nothing may
    be planned to happen in that silence. Falls back to the whole song if it cannot be read."""
    import json

    fp = ta.fingerprint
    if fp in _span_memo:
        return _span_memo[fp]
    f = _path(fp).with_name(f"{fp}_span.json")
    try:
        v = tuple(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        try:
            from . import audio
            m = audio.load(ta.path).mean(0)
            hop = int(0.05 * audio.SR)
            n = len(m) // hop
            db = 10 * np.log10(np.mean(m[:n * hop].reshape(n, hop) ** 2, 1) + 1e-12)
            on = np.nonzero(db > np.percentile(db, 90) - 20.0)[0]
            v = (float(on[0] * 0.05), float((on[-1] + 1) * 0.05)) if len(on) else (0.0, float(ta.duration))
            f.write_text(json.dumps(v), encoding="utf-8")
        except Exception:  # noqa: BLE001
            v = (0.0, float(ta.duration))
    _span_memo[fp] = v
    return v
