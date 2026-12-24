"""Audio input and output.

Decoding goes through ffmpeg so every format people actually have (mp3, m4a/aac,
flac, wav, ogg, opus, aiff) works the same way on Windows.
"""

from __future__ import annotations

import os

import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".opus", ".aiff", ".aif", ".wma"}


class AudioError(RuntimeError):
    pass


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:  # the copy that ships with the imageio-ffmpeg package, for PCs without ffmpeg
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise AudioError("ffmpeg was not found. Install it and try again.") from None


PIPE_BYTES = 8 << 20


def _run(cmd: list[str]) -> tuple[int, bytes, bytes]:
    """Run a command and collect its output: (exit code, stdout, stderr).

    Windows pipes hold 4 KB, so an 80 MB song took 20,000 reads, and each one waits about 5 ms for
    its turn whenever another thread is busy: 0.7 s became 90 s a song (2026-12-24). A big pipe
    and big reads bring that down to about 5 s."""
    if os.name != "nt":
        p = subprocess.run(cmd, capture_output=True, check=False)
        return p.returncode, p.stdout, p.stderr
    import _winapi
    import msvcrt
    import tempfile

    r, w = _winapi.CreatePipe(None, PIPE_BYTES)
    rfd, wfd = msvcrt.open_osfhandle(r, os.O_RDONLY | os.O_BINARY), msvcrt.open_osfhandle(w, os.O_BINARY)
    parts = []
    with tempfile.TemporaryFile() as err:
        try:
            try:
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=wfd, stderr=err)
            finally:
                os.close(wfd)
            with proc:
                try:
                    while chunk := os.read(rfd, PIPE_BYTES):
                        parts.append(chunk)
                except BaseException:
                    proc.kill()
                    raise
        finally:
            os.close(rfd)
        err.seek(0)
        return proc.returncode, b"".join(parts), err.read()


def load(path: str | Path, sr: int = SR) -> np.ndarray:
    """Decode a file to float32 stereo, shape (2, samples), at the given rate."""
    path = Path(path).resolve()
    if not path.is_file():
        raise AudioError(f"File not found: {path}")
    cmd = [
        _ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error",
        # "file:" stops ffmpeg from treating odd file names as protocols or options.
        "-i", f"file:{path}",
        "-vn", "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2", "-ar", str(sr), "pipe:1",
    ]
    code, raw, err = _run(cmd)
    if code != 0:
        msg = err.decode("utf-8", "replace").strip().splitlines()
        raise AudioError(f"Could not decode {path.name}: {msg[-1] if msg else 'unknown ffmpeg error'}")
    data = np.frombuffer(raw, dtype=np.float32)
    if data.size < sr:
        raise AudioError(f"{path.name} is shorter than one second or has no audio stream.")
    return np.ascontiguousarray(data.reshape(-1, 2).T)


def to_mono(x: np.ndarray) -> np.ndarray:
    return x.mean(axis=0) if x.ndim == 2 else x


def save_wav(path: str | Path, x: np.ndarray, sr: int = SR) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), x.T, sr, subtype="PCM_16")


def find_audio_files(folder: str | Path) -> list[Path]:
    folder = Path(folder)
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS)


def gpu_safe_attention() -> None:
    """GTX 16-series cards (no tensor cores) crash in the fused attention kernels with an
    "illegal memory access". The plain math kernel is safe everywhere and, for these models,
    barely slower. Call before running a transformer model on the GPU."""
    try:
        import torch
        if torch.cuda.is_available():
            torch.backends.cuda.enable_flash_sdp(False)
            torch.backends.cuda.enable_mem_efficient_sdp(False)
            torch.backends.cuda.enable_math_sdp(True)
    except Exception:
        pass


_gpu_broken = False


def gpu_ok() -> bool:
    """Use the GPU for the AI models unless it failed earlier in this run or MYDJ_GPU=0."""
    if _gpu_broken or os.environ.get("MYDJ_GPU", "1") == "0":
        return False
    try:
        import torch
        return torch.cuda.is_available()
    except Exception:
        return False


def gpu_failed(err: BaseException) -> bool:
    """True if err is a GPU fault; from then on this run uses the CPU (slower, always works).
    An unstable GPU (an overclock, a driver fault) must never stop the music."""
    global _gpu_broken
    msg = str(err)
    if any(k in msg for k in ("CUDA", "CUBLAS", "cuDNN", "CUDNN", "illegal memory", "out of memory")):
        _gpu_broken = True
        import sys
        print(f"GPU failed, switching to CPU for the rest of this run: {msg[:160]}", file=sys.stderr)
        return True
    return False
