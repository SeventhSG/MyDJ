"""Run the AI models (stem separation, beat tracking) in a helper process.

Two reasons. Memory: the models and what they work in take 1 to 2 GB, so the engine does not
hold them; the helper does, and it quits after IDLE_S without work, handing all of that back to
the PC. Safety: some graphics cards (often tuned ones: overclocked or undervolted) now and then
fault under AI work that games never trigger, and such a fault poisons the process it happens in.

The helper uses the graphics card when there is a usable one (see onnxrt.py: any DirectX 12
card on Windows, CoreML on a Mac), else the CPU. If it dies, the
engine starts a fresh one and tries the song again. A song that fails MAX_TRIES times on the
graphics card is tried once more by a CPU-only helper, which stays for the rest of the run.
After GIVE_UP_AFTER failed songs in a row the engine does the work itself, on the CPU (slower,
but it always works).

Protocol: one line per job on the helper's stdin, "<kind>\\t<input .npy>\\t<output>\\t<CPU threads>", where kind
is "stems", "beats" or "words:<model>", answered by one line on its stdout, "ok" or "err <message>".
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np

from . import hardware

MAX_TRIES = 3          # attempts per song
GIVE_UP_AFTER = 3      # songs in a row that failed on every attempt
JOB_TIMEOUT_S = 600    # a long song split on a slow CPU takes minutes
IDLE_S = 90            # the helper (and its memory) goes after this long with no song

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_lines: queue.Queue | None = None
_failed_songs = 0
_cpu_only = os.environ.get("MYDJ_GPU", "1") == "0"
_last_job = 0.0
_reaper: threading.Thread | None = None
_words_broken = False   # transcription on the graphics card failed: the CPU does it from now on


def _reap() -> None:
    """Stop the helper once it has been idle a while: with the models it holds RAM and video
    memory that the rest of the PC can use."""
    import time
    while True:
        time.sleep(15)
        with _lock:
            # With little memory, hand it back sooner.
            if _proc is not None and time.monotonic() - _last_job > (IDLE_S / 3 if hardware.low_ram() else IDLE_S):
                try:
                    _proc.stdin.close()            # a clean exit: it finishes its loop and frees the card
                    _proc.wait(timeout=10)
                except Exception:  # noqa: BLE001
                    pass
                _stop()


def _start() -> None:
    global _proc, _lines
    # The thread count follows each job (fewer while a set plays).
    n = str(hardware.ai_threads())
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
        _proc.stdin.write(f"{kind}\t{src}\t{dst}\t{hardware.ai_threads()}\n")
        _proc.stdin.flush()
        reply = _lines.get(timeout=JOB_TIMEOUT_S)
    except (OSError, queue.Empty):
        reply = None
    if reply != "ok" or not dst.exists():
        _stop()                              # its state (the card's above all) cannot be trusted any more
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


def _have_model(name: str) -> bool:
    """True if the transcription model is on disk (it may still be downloading)."""
    try:
        from faster_whisper.utils import download_model
        download_model(name, local_files_only=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def words(mono: np.ndarray, model: str) -> list[list] | None:
    """Word timestamps for a 16 kHz mono signal, transcribed on an NVIDIA card: rows of
    [start, end, word, probability]. None if there is no card or it did not work; the caller then
    transcribes on the CPU. Kept apart from stems and beats: a failure here (too little video
    memory) must not move those off the card."""
    global _words_broken, _reaper, _last_job
    import time
    if _words_broken or _cpu_only or not hardware.cuda_count() or not cuda_libs() or not _have_model(model):
        return None

    def read(p: Path):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return None

    with _lock, tempfile.TemporaryDirectory(prefix="mydj_ai_") as d:
        if _reaper is None:
            _reaper = threading.Thread(target=_reap, daemon=True, name="gpu-reaper")
            _reaper.start()
        p = _job(f"words:{model}", np.ascontiguousarray(mono, dtype=np.float32), Path(d), "out.json")
        _last_job = time.monotonic()
        got = read(p) if p is not None else None
    if got is None:
        _words_broken = True
        print("The graphics card did not transcribe the lyrics; the CPU does from now on", file=sys.stderr)
    return got


def cuda_libs() -> list[str]:
    """Folders with NVIDIA's cuBLAS, which transcription needs on the graphics card: the one the
    app downloads (the "nvidia" extra), a CUDA toolkit's, or that of a developer's CUDA build of
    PyTorch. Empty while there is none, and the CPU transcribes."""
    if os.name != "nt":
        return []
    site = [Path(p) for p in sys.path if p.endswith("site-packages")]
    places = ([p / "nvidia" / "cublas" / "bin" for p in site] + [p / "torch" / "lib" for p in site]
              + [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p])
    return next(([str(d)] for d in places if (d / "cublas64_12.dll").is_file()), [])


_whisper = None


def _words(mono: np.ndarray, name: str) -> list[list]:
    """In the helper. Only models already on disk: nothing is downloaded from here."""
    global _whisper
    if os.environ.get("MYDJ_GPU", "1") == "0":
        raise RuntimeError("graphics card switched off")
    if _whisper is None:
        for lib in cuda_libs():
            os.environ["PATH"] = lib + os.pathsep + os.environ.get("PATH", "")
            os.add_dll_directory(lib)
        from faster_whisper import WhisperModel

        # int8 weights save video memory; float32 maths because 16 series cards are known to lose
        # words in float16.
        _whisper = WhisperModel(name, device="cuda", compute_type="int8_float32", local_files_only=True)
    from .words import run_model

    return run_model(_whisper, mono)


def _serve() -> None:
    """The helper: run jobs until stdin closes. Each model loads the first time it is needed."""
    from . import audio, onnxrt

    for line in sys.stdin:
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 2:                       # older engines sent two fields
            parts = ["stems", *parts]
        kind, src, dst = parts[:3]
        try:
            threads = max(1, int(parts[3])) if len(parts) > 3 else 0
            if kind == "stems":
                np.save(dst, onnxrt.separate(np.load(src), threads))
            elif kind == "beats":
                b, db = onnxrt.beats(np.load(src), audio.SR, threads)
                np.savez(dst, beats=np.asarray(b, dtype=float), downbeats=np.asarray(db, dtype=float))
            elif kind.startswith("words:"):
                onnxrt.free()                 # leave the video memory to the transcription
                Path(dst).write_text(json.dumps(_words(np.load(src), kind[6:])), encoding="utf-8")
            else:
                raise ValueError(f"unknown job {kind!r}")
            print("ok", flush=True)
        except Exception as e:  # noqa: BLE001
            print("err " + " ".join(str(e).split())[:300], flush=True)
            sys.exit(3)                      # a GPU fault can leave the card unusable in this process


if __name__ == "__main__":
    if os.name != "nt":
        os.nice(5)       # what BELOW_NORMAL_PRIORITY_CLASS does on Windows
    _serve()
