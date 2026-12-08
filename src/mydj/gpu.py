"""Run the vocal splitter on the graphics card in a helper process.

Some cards (often tuned ones: overclocked or undervolted) now and then fault under AI work
that games never trigger. A CUDA fault poisons the process it happens in, so the engine never
touches CUDA itself: a helper process does, and if it dies the engine starts a fresh one and
tries the song again. After MAX_TRIES failed songs in a row it stops trying for this run, and
the CPU does the work (slower, always works).

Protocol: one line per job on the helper's stdin, "<input .npy>\\t<output .npy>", answered by
one line on its stdout, "ok" or "err <message>".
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
JOB_TIMEOUT_S = 180
IDLE_S = 90            # the helper (and its video memory) goes after this long with no song

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_lines: queue.Queue | None = None
_failed_songs = 0
_last_job = 0.0
_reaper: threading.Thread | None = None


def _reap() -> None:
    """Stop the helper once it has been idle a while: it holds about 1 GB of video memory and
    several hundred MB of RAM that games and the rest of the PC can use. It restarts on demand."""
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
    env = dict(os.environ, MYDJ_GPU_WORKER="1", PYTHONIOENCODING="utf-8")
    _proc = subprocess.Popen(
        [sys.executable, "-m", "mydj.gpu"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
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


def _job(x: np.ndarray, tmp: Path) -> np.ndarray | None:
    if _proc is None or _proc.poll() is not None:
        _start()
    src, dst = tmp / "in.npy", tmp / "out.npy"
    np.save(src, x)
    dst.unlink(missing_ok=True)
    try:
        _proc.stdin.write(f"{src}\t{dst}\n")
        _proc.stdin.flush()
        reply = _lines.get(timeout=JOB_TIMEOUT_S)
    except (OSError, queue.Empty):
        reply = None
    if reply != "ok":
        _stop()                              # its CUDA state cannot be trusted any more
        return None
    v = np.load(dst)
    return v if _sane(x, v) else None


def separate(x: np.ndarray) -> np.ndarray | None:
    """Vocals and drums for x (2, n) at 44.1 kHz as one (4, n) array, or None if the GPU could not do it."""
    global _failed_songs
    if _failed_songs >= GIVE_UP_AFTER:
        return None
    global _reaper, _last_job
    import time
    with _lock, tempfile.TemporaryDirectory(prefix="mydj_gpu_") as d:
        if _reaper is None:
            _reaper = threading.Thread(target=_reap, daemon=True, name="gpu-reaper")
            _reaper.start()
        for _ in range(MAX_TRIES):
            v = _job(np.ascontiguousarray(x, dtype=np.float32), Path(d))
            _last_job = time.monotonic()
            if v is not None:
                _failed_songs = 0
                return v
        _failed_songs += 1
        print(f"GPU could not split this song in {MAX_TRIES} tries; using the CPU", file=sys.stderr)
        return None


def _serve() -> None:
    """The helper: load the model on the GPU once, then split songs until stdin closes."""
    from . import stems

    stems._get_model()
    for line in sys.stdin:
        src, dst = line.rstrip("\n").split("\t")
        try:
            np.save(dst, stems._separate(np.load(src)))
            print("ok", flush=True)
        except Exception as e:  # noqa: BLE001
            print("err " + " ".join(str(e).split())[:300], flush=True)
            sys.exit(3)                      # a GPU fault leaves CUDA unusable in this process


if __name__ == "__main__":
    _serve()
