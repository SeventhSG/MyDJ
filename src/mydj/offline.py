"""Offline decks: the set on the decks as one finished mix, for a phone to keep.

The mix is made from the same rendered songs the live player uses, so every transition sounds as
it does live. The phone then copies three files, in pieces, over its encrypted link:
  mix.m4a      the whole set, AAC
  bands.bin    the spectrum the visuals move to: BANDS bytes a frame, FPS frames a second
  plan.json    songs, transitions and beats, without any path on this PC

Copies wait here until the phone has them, for KEEP_S at most.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

SR = 44100
CHUNK_S = 10.0
WARMUP_S = 0.5
FPS = 25
BANDS = 24
KBPS = 192
KEEP_S = 3 * 24 * 3600
READ_MAX = 96 * 1024
PARTS = {"mix": "mix.m4a", "bands": "bands.bin", "plan": "plan.json"}
_ID = re.compile(r"^[0-9a-f]{32}$")

_job_lock = threading.Lock()
_job: dict | None = None


class Cancelled(RuntimeError):
    pass


def root() -> Path:
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "offline"


def _folder(ident) -> Path:
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        raise ValueError("Unknown offline deck")
    return root() / ident


class Bands:
    """The live spectrum (spectrum.rs) for a finished mix: the same filters and level range."""

    def __init__(self):
        from scipy.signal import lfilter

        self._lfilter = lfilter
        self.coef = []
        for i in range(BANDS):
            w = 2 * np.pi * 40.0 * 400.0 ** (i / (BANDS - 1)) / SR
            al = np.sin(w) / 8.0
            a0 = 1 + al
            self.coef.append((np.array([al / a0, 0.0, -al / a0]), np.array([1.0, -2 * np.cos(w) / a0, (1 - al) / a0])))
        self.z = [np.zeros(2) for _ in range(BANDS)]
        self.env = np.zeros(BANDS)
        self.hop = SR // FPS
        self.fall = float(np.exp(-1.0 / (0.12 * FPS)))
        self.rest = np.zeros(0)

    def feed(self, y: np.ndarray) -> bytes:
        x = np.concatenate([self.rest, y.mean(axis=1)])
        n = len(x) // self.hop
        self.rest = x[n * self.hop:]
        if not n:
            return b""
        x = x[:n * self.hop]
        peak = np.empty((n, BANDS))
        for i, (b, a) in enumerate(self.coef):
            v, self.z[i] = self._lfilter(b, a, x, zi=self.z[i])
            peak[:, i] = np.abs(v).reshape(n, self.hop).max(axis=1)
        out = np.empty_like(peak)
        for k in range(n):
            self.env = np.maximum(peak[k], self.env * self.fall)
            out[k] = self.env
        db = np.clip(20 * np.log10(out + 1e-6), -90, 0)
        return np.round((db + 90) / 90 * 255).astype(np.uint8).tobytes()


def _chunk(decks, metas, t0: float, t1: float) -> np.ndarray:
    """Session.chunk for a set that may no longer be the one on the decks."""
    from .render import limit

    a0, a1 = int(round((t0 - WARMUP_S) * SR)), int(round(t1 * SR))
    out = np.zeros((a1 - a0, 2), dtype=np.float32)
    for i in metas:
        f, s0, n = metas[i]
        lo, hi = max(a0, s0), min(a1, s0 + n)
        if hi <= lo:
            continue
        mm = np.memmap(f, dtype=np.float32, mode="r", shape=(n, 2))
        out[lo - a0:hi - a0] += mm[lo - s0:hi - s0]
        del mm
    return np.ascontiguousarray(limit(out.T).T[int(round(WARMUP_S * SR)):])


def _give_way(s, stop: threading.Event) -> None:
    """Let the playing set get well ahead before using the CPU for a copy."""
    while s.streaming and s.next_chunk_t < min(s.play_t + 20, s.mix.duration if s.mix else 0):
        if stop.wait(0.25):
            raise Cancelled("Cancelled")


def _plan(tl: dict) -> dict:
    """The timeline without anything about this PC: no file paths, no planner notes."""
    decks = [{k: v for k, v in d.items() if k not in ("path", "wave_key")} for d in tl["decks"]]
    trans = [{k: v for k, v in t.items() if k not in ("why", "alternatives")} for t in tl["transitions"]]
    return {"duration": tl["duration"], "decks": decks, "transitions": trans}


def sweep(now: float | None = None) -> None:
    """Remove copies nobody fetched, and what a crash left behind."""
    if not root().is_dir():
        return
    for d in root().iterdir():
        try:
            if d.is_dir() and _ID.fullmatch(d.name) and (now or time.time()) - d.stat().st_mtime > KEEP_S:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def make(s, name: str = "", prepare=None) -> dict:
    """Mix the set on the decks into an offline copy. One at a time. Returns its info."""
    global _job
    from . import serve
    from .audio import _ffmpeg

    with s.lock:
        if s.mix is None:
            raise ValueError("Make a set first, then save it to the phone")
        if s._append_q:
            raise ValueError("Songs are still being added to the set. Try again when they are in")
        mix, tl = s.mix, s._tl(s.mix)
    ident, stop = secrets.token_hex(16), threading.Event()
    with _job_lock:
        if _job is not None:
            raise ValueError("Another offline deck is being made")
        _job = {"id": ident, "stop": stop, "done": 0.0}
    folder = root() / ident
    proc = None
    try:
        serve.background_priority()
        sweep()
        folder.mkdir(parents=True)
        plan = _plan(tl)
        dur = float(mix.duration)
        if shutil.disk_usage(folder).free < dur * KBPS * 125 * 2 + (1 << 30):
            raise RuntimeError("This PC is low on disk space")
        flags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        errors = tempfile.TemporaryFile()
        proc = subprocess.Popen(
            [_ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2",
             "-i", "pipe:0", "-c:a", "aac", "-b:a", f"{KBPS}k", "-movflags", "+faststart", "-y", str(folder / PARTS["mix"])],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors, creationflags=flags)
        bands = Bands()
        prepare = prepare or (lambda i, d: _prepare(s, i, d))
        with open(folder / PARTS["bands"], "wb") as bf:
            t = 0.0
            while t < dur:
                if stop.is_set():
                    raise Cancelled("Cancelled")
                _give_way(s, stop)
                t1 = min(dur, t + CHUNK_S)
                for attempt in range(3):
                    try:
                        need = [i for i, d in enumerate(mix.decks) if serve._in_window(d, t, t1)]
                        y = _chunk(mix.decks, {i: prepare(i, mix.decks[i]) for i in need}, t, t1)
                        break
                    except FileNotFoundError:      # the live set dropped that render meanwhile: make it again
                        if attempt == 2:
                            raise
                proc.stdin.write(y.astype("<f4").tobytes())
                bf.write(bands.feed(y))
                t = t1
                _job["done"] = t / dur
                s.out.event("offline", id=ident, stage="mixing", done=round(t / dur, 4))
        proc.stdin.close()
        if proc.wait(timeout=600) != 0:
            errors.seek(0)
            raise RuntimeError("Could not encode the mix: " + errors.read().decode("utf-8", "replace").strip()[-200:])
        (folder / PARTS["plan"]).write_text(json.dumps(plan, default=serve._jsonable), encoding="utf-8")
        info = {"id": ident, "name": str(name).strip()[:80] or plan["decks"][0]["title"], "duration": dur,
                "songs": len(plan["decks"]), "made": int(time.time()), "fps": FPS,
                "sizes": {k: (folder / f).stat().st_size for k, f in PARTS.items()}}
        (folder / "info.json").write_text(json.dumps(info), encoding="utf-8")
        s.out.event("offline", id=ident, stage="ready", done=1, info=info)
        return info
    except BaseException as e:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        shutil.rmtree(folder, ignore_errors=True)
        s.out.event("offline", id=ident, stage="cancelled" if isinstance(e, Cancelled) else "failed", done=0)
        if isinstance(e, Cancelled):
            return {"cancelled": True}         # asked for: not an error to show anywhere
        if isinstance(e, BrokenPipeError):
            raise RuntimeError("The audio encoder stopped") from e
        raise
    finally:
        with _job_lock:
            _job = None


def _prepare(s, i: int, d):
    from . import serve

    with s.lock:
        lk = s.deck_locks.setdefault(i, threading.Lock())
    with lk:
        f = s._prepare_file(i, d, trial=True)
    return serve._deck_meta(f, d)


def cancel() -> dict:
    with _job_lock:
        if _job is not None:
            _job["stop"].set()
    return {"cancelled": True}


def listing() -> dict:
    """Finished copies waiting for the phone, and the one being made: a phone that lost its link
    while the PC worked picks up from here."""
    done = []
    if root().is_dir():
        for d in root().iterdir():
            try:
                if _ID.fullmatch(d.name):
                    done.append(json.loads((d / "info.json").read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
    with _job_lock:
        job = {"id": _job["id"], "done": round(_job["done"], 4)} if _job else None
    return {"ready": sorted(done, key=lambda x: -x["made"]), "making": job}


def read(ident, part, offset) -> dict:
    """One piece of a copy, base64. Only the three known files of a known copy can be read."""
    f = _folder(ident) / PARTS.get(part if isinstance(part, str) else "", "?")
    if f.name not in PARTS.values() or not (f.parent / "info.json").is_file():
        raise ValueError("Unknown offline deck")
    if type(offset) is not int or offset < 0:
        raise ValueError("Bad offset")
    with open(f, "rb") as h:
        h.seek(offset)
        return {"data": base64.b64encode(h.read(READ_MAX)).decode("ascii")}


def drop(ident) -> dict:
    d = _folder(ident)
    if (d / "info.json").is_file():
        shutil.rmtree(d, ignore_errors=True)
    return {"dropped": True}
