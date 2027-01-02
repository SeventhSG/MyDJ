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

Running out of memory is none of that: the CPU needs as much. It raises LowMemory, which the user
sees, and the song can be tried again later. Only when Windows has memory to spare, so it was the
card's own memory that ran out, does the CPU take over.

Protocol: one line per job on the helper's stdin, "<kind>\\t<input .npy>\\t<output>\\t<CPU threads>", where kind
is "stems", "beats" or "words:<model>", answered by one line on its stdout, "ok", "err <message>" or "oom <GB Windows has left> <message>". Before that
come any number of "at <stage> <done> <total> <device>" lines: the helper is alive and this far. A
helper that says nothing for STALL_S is taken for hung.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

from . import hardware
from .onnxrt import free as free_models, out_of_memory

MAX_TRIES = 3          # attempts per song
GIVE_UP_AFTER = 3      # songs in a row that failed on every attempt
JOB_TIMEOUT_S = 600    # no sign of life for this long on the CPU (or in a transcription): hung
STALL_S = 180          # the same on the graphics card, where one piece takes a second or so
MAX_HANGS = 2          # a card that hung this often is not asked again: the CPU takes over
IDLE_S = 90            # the helper (and its memory) goes after this long with no song

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_lines: queue.Queue | None = None
_failed_songs = 0
_cpu_only = os.environ.get("MYDJ_GPU", "1") == "0"
_last_job = 0.0
_reaper: threading.Thread | None = None
_errors: deque = deque(maxlen=40)     # the last lines of the helper's stderr
on_step = None          # serve.py listens: on_step(label, kind, stage, done, total, device)
on_cpu = None           # serve.py listens: on_cpu(message) once the card is given up on
_words_broken = False   # transcription on the graphics card failed: the CPU does it from now on


class LowMemory(RuntimeError):
    """Windows has no memory left for the models. Its text is for the user."""


class DiskFull(LowMemory):
    """No room to write what the models work with. Handled the same: stop and say so."""


def disk_full(folder) -> DiskFull:
    _log(f"the disk with {folder} is full")
    where = f"drive {Path(folder).drive}" if Path(folder).drive else "the disk"
    return DiskFull(f"The disk is full, so MyDJ cannot listen to songs. Free some space on {where}, then prep again.")


class _Hung(Exception):
    pass


class Preempted(Exception):
    """The job made way for a song somebody is waiting for. Try it again afterwards."""


_now: dict = {}                 # the job in the helper: label, device, share done
_bumped: str | None = None      # the label of a job that was stopped for another
_way = threading.Lock()         # a job cannot end, nor the next one begin, while it is being stopped


def make_way(*wanted: str) -> bool:
    """Stop a job on the processor that is for none of the songs somebody waits for: it can take
    minutes, and they would wait behind it. On the graphics card, or nearly done, it may finish.
    All waiting songs are named, or two of them would stop each other for ever."""
    global _bumped

    def one(p):
        return os.path.normcase(os.path.realpath(p))

    with _way:
        job = dict(_now)
        if (not job or not job["label"] or not wanted or job["device"] != "cpu" or job["share"] > 0.75
                or job["kind"].startswith("words") or one(job["label"]) in map(one, wanted)):
            return False
        _bumped = job["label"]
        _log("a requested song comes first: stopping the song in the works")
        _stop()
        return True


def _log(text: str) -> None:
    """One line in engine.log, on disk at once: the engine may be killed right after."""
    print(f"{time.strftime('%H:%M:%S')} AI helper: {text}", file=sys.stderr, flush=True)


def _to_cpu(why: str) -> None:
    """The graphics card is out for the rest of this run. The user hears it: every song takes longer now."""
    global _cpu_only
    _cpu_only = True
    _log(f"{why}; the CPU does it from now on")
    if on_cpu is not None:
        try:
            on_cpu("Your graphics card could not run the AI, so your processor does it from now on. Learning a song takes longer; the rest works the same.")
        except Exception:  # noqa: BLE001 - only to tell
            pass


def low_memory(why: str = "") -> LowMemory:
    _log(f"out of memory: {why}")
    return LowMemory(hardware.low_memory_text())


def here(fn, *args):
    """Run a model in this process (the last resort), and let go of its memory afterwards."""
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001
        if out_of_memory(e):
            raise low_memory(str(e)[:300]) from e
        raise
    finally:
        free_models()


def _reap() -> None:
    """Stop the helper once it has been idle a while: with the models it holds RAM and video
    memory that the rest of the PC can use."""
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


COMMAND = ["-m", "mydj.gpu"]


def _start() -> None:
    global _proc, _lines
    # The thread count follows each job (fewer while a set plays).
    n = str(hardware.ai_threads())
    env = dict(os.environ, MYDJ_GPU_WORKER="1", PYTHONIOENCODING="utf-8",
               OMP_NUM_THREADS=n, MKL_NUM_THREADS=n, OPENBLAS_NUM_THREADS=n)
    if _cpu_only:
        env["MYDJ_GPU"] = "0"
    _proc = subprocess.Popen(
        [sys.executable, *COMMAND], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, env=env, text=True, encoding="utf-8", errors="replace",
        # Below normal priority: when the CPU is busy, the playing set wins over learning.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    _lines = queue.Queue()
    proc, lines = _proc, _lines

    def pump():
        for line in proc.stdout:
            lines.put(line.rstrip("\n"))
        lines.put(None)                      # the helper exited

    def errors():
        for line in proc.stderr:
            if line.strip():
                _errors.append(line.rstrip())
                _log(line.rstrip())

    _errors.clear()
    threading.Thread(target=pump, daemon=True, name="gpu-out").start()
    threading.Thread(target=errors, daemon=True, name="gpu-err").start()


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


def _exit_code() -> int | None:
    try:
        return _proc.wait(timeout=5) if _proc is not None else None
    except subprocess.TimeoutExpired:
        return None


def _job(kind: str, x: np.ndarray, tmp: Path, out: str, label: str = "") -> Path | None:
    """One try. None if it failed; LowMemory if there was no memory for it; _Hung if it went silent."""
    global _bumped
    src, dst = tmp / "in.npy", tmp / out
    dst.unlink(missing_ok=True)
    device, stage, reply, why = "", "", None, ""
    words = kind.startswith("words")     # its own rules: a failure must not move the rest off the card
    try:
        np.save(src, x)
        _now.update(kind=kind, label=label, device="", share=0.0)
        if _proc is None or _proc.poll() is not None:
            _start()
        _proc.stdin.write(f"{kind}\t{src}\t{dst}\t{hardware.ai_threads()}\n")
        _proc.stdin.flush()
        while True:
            slow = _cpu_only or device == "cpu" or stage == "download" or words
            reply = _lines.get(timeout=JOB_TIMEOUT_S if slow else STALL_S)
            if reply is None or not reply.startswith("at "):
                break
            _, stage, done, total, device = (reply + " ").split(" ")[:5]
            _now.update(device=device if stage == "run" else "", share=int(done) / max(1, int(total)))
            if on_step is not None:
                try:
                    on_step(label, kind, stage, int(done), int(total), device)
                except Exception:  # noqa: BLE001 - only for show
                    pass
    except queue.Empty:
        _log(f"no sign of life while working on {kind} ({device or 'starting'}), stopped")
        _stop()
        raise _Hung from None
    except OSError as e:
        if out_of_memory(e):
            _stop()
            raise low_memory(str(e)) from e
        if e.errno == 28 or getattr(e, "winerror", None) == 112:
            _stop()
            raise disk_full(tmp) from e
        why = str(e)
    finally:
        with _way:
            _now.clear()
            gone, _bumped = _bumped == label and bool(label), None if _bumped == label else _bumped
    if reply == "ok" and dst.exists():
        return dst
    if gone:
        _stop()
        raise Preempted
    code = _exit_code()
    text = reply or why or "it stopped without an answer"
    _log(f"{kind} failed: {text} (exit code {code if code is None else hex(code & 0xFFFFFFFF)})")
    tail = " ".join(_errors)
    _stop()                              # its state (the card's above all) cannot be trusted any more
    if reply and reply.startswith("oom "):
        free = float(reply.split(" ", 2)[1])
        if words and free >= 1.5:
            return None
        if _cpu_only or free < hardware.AI_GB:
            raise low_memory(text)
        _to_cpu(f"the graphics card's own memory is too small ({free:.1f} GB free in Windows)")
        return None
    if "[Errno 28]" in text:
        raise disk_full(tmp)
    # A process that dies for want of memory often cannot say so: 0xC0000017 and 0xC000012D.
    if not reply and ((code or 0) & 0xFFFFFFFF in (0xC0000017, 0xC000012D) or out_of_memory(tail)):
        raise low_memory(tail[-300:] or text)
    return None


def _run(kind: str, x: np.ndarray, out: str, read, label: str = ""):
    """Run one job in the helper with retries; read(path) turns its output into the result, or
    None if the output is not believable. None in the end means: do it in this process."""
    global _failed_songs, _reaper, _last_job
    if _failed_songs >= GIVE_UP_AFTER:
        return None
    with _lock, tempfile.TemporaryDirectory(prefix="mydj_ai_", ignore_cleanup_errors=True) as d:
        if _reaper is None:
            _reaper = threading.Thread(target=_reap, daemon=True, name="gpu-reaper")
            _reaper.start()
        tries = hangs = 0
        while True:
            was_cpu, short = _cpu_only, None
            try:
                p = _job(kind, x, Path(d), out, label)
            except _Hung:
                p = None
                hangs += 1
            except LowMemory as e:
                p, short = None, e
                if isinstance(e, DiskFull):
                    raise
            _last_job = time.monotonic()
            y = read(p) if p is not None else None
            if y is not None:
                _failed_songs = 0
                return y
            tries += 1
            if short is not None:
                # Windows may still make the page file bigger: worth another try, after a moment.
                # If not, stop here. The CPU needs as much memory, and so does the engine itself.
                if was_cpu or (hardware.memory_headroom_gb() or 0) < hardware.AI_GB:
                    raise short
                time.sleep(3)
            if was_cpu:                  # the CPU gets one try (its own, after the card's)
                break
            if not _cpu_only and (tries >= MAX_TRIES or hangs >= MAX_HANGS):
                _stop()
                _to_cpu("the graphics card could not run the AI models")
        _failed_songs += 1
        _log(f"could not do this song ({kind}); the engine does it")
        return None


def separate(x: np.ndarray, label: str = "") -> np.ndarray | None:
    """Vocals and drums for x (2, n) at 44.1 kHz as one (4, n) array, or None if the helper could not."""
    x = np.ascontiguousarray(x, dtype=np.float32)

    def read(p: Path):
        v = np.load(p)
        return v if _sane(x, v) else None

    return _run("stems", x, "out.npy", read, label)


def beats(mono: np.ndarray, label: str = "") -> tuple[np.ndarray, np.ndarray] | None:
    """Beat and downbeat times (seconds) for a mono signal at audio.SR, or None if the helper could not."""
    m = np.ascontiguousarray(mono, dtype=np.float32)

    def read(p: Path):
        with np.load(p) as z:
            b, db = np.asarray(z["beats"], dtype=float), np.asarray(z["downbeats"], dtype=float)
        if not (np.isfinite(b).all() and np.isfinite(db).all()):
            return None
        return b, db

    return _run("beats", m, "out.npz", read, label)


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
        try:
            p = _job(f"words:{model}", np.ascontiguousarray(mono, dtype=np.float32), Path(d), "out.json")
        except _Hung:
            p = None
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

    def step(stage, done, total, device):
        print(f"at {stage} {done} {total} {device or '-'}", flush=True)

    onnxrt.step = step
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
            text = " ".join(f"{type(e).__name__}: {e}".split())[:400]
            free = hardware.commit_free_gb()
            print(f"oom {-1 if free is None else free:.1f} {text}" if out_of_memory(e) else f"err {text}", flush=True)
            sys.exit(3)                      # a GPU fault can leave the card unusable in this process


if __name__ == "__main__":
    if os.name != "nt":
        os.nice(5)       # what BELOW_NORMAL_PRIORITY_CLASS does on Windows
    _serve()
