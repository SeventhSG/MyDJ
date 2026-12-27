"""Run the AI models (stem separation, beat tracking) in a helper process.

Two reasons. Memory: PyTorch alone takes about 700 MB once imported, and the models a few
hundred more, so the engine never imports it; the helper does, and it quits after IDLE_S
without work, handing all of that back to the PC. Safety: some graphics cards (often tuned
ones: overclocked or undervolted) now and then fault under AI work that games never trigger,
and a CUDA fault poisons the process it happens in.

The helper uses the graphics card when there is a usable one, else the CPU. If it dies, the
engine starts a fresh one and tries the song again. A song that fails MAX_TRIES times on the
graphics card is tried once more by a CPU-only helper, which stays for the rest of the run.
After GIVE_UP_AFTER failed songs in a row the engine does the work itself (slower, and it then
holds PyTorch, but it always works).

Protocol: one line per job on the helper's stdin, "<kind>\\t<input .npy>\\t<output>", where kind
is "stems" or "beats", answered by one line on its stdout, "ok" or "err <message>".
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np

MAX_TRIES = 3          # attempts per song
GIVE_UP_AFTER = 3      # songs in a row that failed on every attempt
JOB_TIMEOUT_S = 600    # a long song split on a slow CPU takes minutes
IDLE_S = 90            # the helper (and its memory) goes after this long with no song

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
HELPER_THREADS = max(2, (os.cpu_count() or 6) // 3)
_lines: queue.Queue | None = None
_failed_songs = 0
_cpu_only = os.environ.get("MYDJ_GPU", "1") == "0"
_last_job = 0.0
_reaper: threading.Thread | None = None


def _reap() -> None:
    """Stop the helper once it has been idle a while: with PyTorch and the models it holds
    1 to 2 GB of RAM (and about 1 GB of video memory) that the rest of the PC can use."""
    import time
    while True:
        time.sleep(15)
        with _lock:
            if _proc is not None and time.monotonic() - _last_job > IDLE_S:
                try:
                    _proc.stdin.close()            # a clean exit: it finishes its loop and frees CUDA
                    _proc.wait(timeout=10)
                except Exception:  # noqa: BLE001
                    pass
                _stop()


def _start() -> None:
    global _proc, _lines
    # A third of the cores at most: the set must keep playing while a song is learned.
    n = str(HELPER_THREADS)
    env = dict(os.environ, MYDJ_GPU_WORKER="1", PYTHONIOENCODING="utf-8",
               OMP_NUM_THREADS=n, MKL_NUM_THREADS=n, OPENBLAS_NUM_THREADS=n)
    if _cpu_only:
        env["MYDJ_GPU"] = "0"
    _proc = subprocess.Popen(
        [sys.executable, "-m", "mydj.gpu"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8",
        # Below normal priority: when the CPU is busy, the playing set wins over learning.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    _lines = queue.Queue()
    proc, lines = _proc, _lines

    def pump():
        for line in proc.stdout:
            lines.put(line.rstrip("\n"))
        lines.put(None)                      # the helper exited

    threading.Thread(target=pump, daemon=True, name="gpu-out").start()


def _stop() -> None:
    """Kill the helper and everything it started. On Windows a venv's python.exe is a launcher
    that runs the real interpreter as its child: killing only the launcher left the real helper
    running, still holding the GPU and its memory (found 2026-12-08: a hung split kept going)."""
    global _proc
    if _proc is not None:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(_proc.pid)], capture_output=True,
                               timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _proc.kill()
        except Exception:  # noqa: BLE001
            pass
    _proc = None


def _sane(x: np.ndarray, v: np.ndarray) -> bool:
    """A bad memory read can return garbage instead of crashing: reject what cannot be vocals."""
    if v.shape != (4, x.shape[1]) or not np.isfinite(v).all():
        return False
    w = 44100 * 5
    n = x.shape[1] // w * w
    if n == 0:
        return True
    rx = np.sqrt((x[:, :n] ** 2).reshape(2, -1, w).mean(axis=(0, 2)))
    for k in (0, 2):                    # vocals, then drums
        rv = np.sqrt((v[k:k + 2, :n] ** 2).reshape(2, -1, w).mean(axis=(0, 2)))
        if not (rv <= rx * 2.0 + 1e-3).all():
            return False
    return True


def _job(kind: str, x: np.ndarray, tmp: Path, out: str) -> Path | None:
    if _proc is None or _proc.poll() is not None:
        _start()
    src, dst = tmp / "in.npy", tmp / out
    np.save(src, x)
    dst.unlink(missing_ok=True)
    try:
        _proc.stdin.write(f"{kind}\t{src}\t{dst}\n")
        _proc.stdin.flush()
        reply = _lines.get(timeout=JOB_TIMEOUT_S)
    except (OSError, queue.Empty):
        reply = None
    if reply != "ok" or not dst.exists():
        _stop()                              # its state (CUDA above all) cannot be trusted any more
        return None
    return dst


def _run(kind: str, x: np.ndarray, out: str, read):
    """Run one job in the helper with retries; read(path) turns its output into the result, or
    None if the output is not believable. None in the end means: do it in this process."""
    global _failed_songs, _cpu_only, _reaper, _last_job
    import time
    if _failed_songs >= GIVE_UP_AFTER:
        return None
    with _lock, tempfile.TemporaryDirectory(prefix="mydj_ai_") as d:
        if _reaper is None:
            _reaper = threading.Thread(target=_reap, daemon=True, name="gpu-reaper")
            _reaper.start()
        rounds = [False] if _cpu_only else [False, True]   # then once more on a CPU-only helper
        for to_cpu in rounds:
            if to_cpu:
                _cpu_only = True
                _stop()
                print("The graphics card could not run the AI models; the CPU does from now on", file=sys.stderr)
            for _ in range(1 if to_cpu else MAX_TRIES):
                p = _job(kind, x, Path(d), out)
                _last_job = time.monotonic()
                y = read(p) if p is not None else None
                if y is not None:
                    _failed_songs = 0
                    return y
        _failed_songs += 1
        print(f"The AI helper could not do this song ({kind}); the engine does it", file=sys.stderr)
        return None


def separate(x: np.ndarray) -> np.ndarray | None:
    """Vocals and drums for x (2, n) at 44.1 kHz as one (4, n) array, or None if the helper could not."""
    x = np.ascontiguousarray(x, dtype=np.float32)

    def read(p: Path):
        v = np.load(p)
        return v if _sane(x, v) else None

    return _run("stems", x, "out.npy", read)


def beats(mono: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """Beat and downbeat times (seconds) for a mono signal at audio.SR, or None if the helper could not."""
    m = np.ascontiguousarray(mono, dtype=np.float32)

    def read(p: Path):
        with np.load(p) as z:
            b, db = np.asarray(z["beats"], dtype=float), np.asarray(z["downbeats"], dtype=float)
        if not (np.isfinite(b).all() and np.isfinite(db).all()):
            return None
        return b, db

    return _run("beats", m, "out.npz", read)


def _serve() -> None:
    """The helper: run jobs until stdin closes. Each model loads the first time it is needed."""
    try:
        import torch
        torch.set_num_threads(HELPER_THREADS)
    except Exception:  # noqa: BLE001 - no torch: the jobs will say so
        pass
    for line in sys.stdin:
        parts = line.rstrip("\n").split("\t")
        kind, src, dst = parts if len(parts) == 3 else ("stems", *parts)   # older engines sent two fields
        try:
            if kind == "stems":
                from . import stems
                np.save(dst, stems._separate(np.load(src)))
            elif kind == "beats":
                from . import analysis, audio
                b, db = analysis._beat_tracker()(np.load(src), audio.SR)
                np.savez(dst, beats=np.asarray(b, dtype=float), downbeats=np.asarray(db, dtype=float))
            else:
                raise ValueError(f"unknown job {kind!r}")
            print("ok", flush=True)
        except Exception as e:  # noqa: BLE001
            print("err " + " ".join(str(e).split())[:300], flush=True)
            sys.exit(3)                      # a GPU fault leaves CUDA unusable in this process


if __name__ == "__main__":
    if os.name != "nt":
        os.nice(5)       # what BELOW_NORMAL_PRIORITY_CLASS does on Windows
    _serve()
