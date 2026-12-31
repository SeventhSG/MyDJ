"""The AI models on ONNX Runtime: stem separation (htdemucs), beat tracking (Beat This!) and genre.

On Windows they run on any DirectX 12 graphics card (NVIDIA, AMD, Intel, integrated) through
DirectML, on a Mac through CoreML, and everywhere else, or if that fails, on the CPU.

MyDJ carries the shape of each network (data/<name>.onnx) but not its weights: the Demucs weights
are licensed for scientific use only. build() downloads the authors' own checkpoint on the user's
PC and writes the weights beside a copy of the graph, without PyTorch. tools/export_onnx.py makes
the graphs.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import pickle
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from scipy import fft as sfft
from scipy.ndimage import maximum_filter1d

SR = 44100
SEG, NFFT, HOP = 343980, 4096, 1024           # htdemucs: 7.8 s pieces, its own spectrogram
OVERLAP = 0.1
BEAT_SR, BEAT_HOP, BEAT_FFT = 22050, 441, 1024
BEAT_CHUNK, BEAT_BORDER = 1500, 6

DATA = Path(__file__).parent / "data"

# Where the weights come from: the authors' own servers, checked byte for byte.
CHECKPOINTS = {
    "htdemucs": ("955717e8-8726e21a.th",
                 "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th",
                 "8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4"),
    "beat": ("beat_this-final0.ckpt",
             "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/final0.ckpt",
             "8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331"),
}


def models_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    d = Path(base) / "MyDJ" / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------- reading a checkpoint

class _Inert:
    """Stands in for every class a checkpoint names besides its tensors. Nothing of it runs."""

    def __init__(self, *args, **kwargs):
        pass

    def __setstate__(self, state):
        pass

    def __setitem__(self, key, value):
        pass

    def append(self, value):
        pass

    def extend(self, values):
        pass


_STORAGES = {"FloatStorage": np.float32, "HalfStorage": np.float16, "DoubleStorage": np.float64,
             "LongStorage": np.int64, "IntStorage": np.int32, "ShortStorage": np.int16,
             "CharStorage": np.int8, "ByteStorage": np.uint8, "BoolStorage": np.bool_}


def _tensor(storage: np.ndarray, offset, size, stride, *rest) -> np.ndarray:
    n = int(np.prod(size, dtype=np.int64))
    run = 1
    for length, step in zip(reversed(size), reversed(stride)):
        if length != 1 and step != run:
            raise ValueError("unexpected tensor layout in the checkpoint")
        run *= length
    return storage[offset:offset + n].reshape(tuple(size))


class _Unpickler(pickle.Unpickler):
    """Unpickles a PyTorch checkpoint into numpy arrays. Only the few names below resolve to
    anything that does something, so a damaged or hostile file cannot run code."""

    def __init__(self, file, read):
        super().__init__(file)
        self._read = read

    def find_class(self, module, name):
        if (module, name) == ("collections", "OrderedDict"):
            return collections.OrderedDict
        if module == "torch._utils" and name == "_rebuild_tensor_v2":
            return _tensor
        if module == "torch._utils" and name == "_rebuild_parameter":
            return lambda data, *rest: data
        if module == "torch" and name in _STORAGES:
            return _STORAGES[name]
        return _Inert

    def persistent_load(self, pid):
        _, dtype, key, _, _ = pid          # ("storage", type, key, device, number of elements)
        return np.frombuffer(self._read(key), dtype=dtype)


def read_checkpoint(path: str | Path) -> dict[str, np.ndarray]:
    """The weights in a PyTorch checkpoint (zip format), without PyTorch."""
    with zipfile.ZipFile(path) as z:
        pkl = next(n for n in z.namelist() if n.endswith("/data.pkl"))
        root = pkl[: -len("data.pkl")]
        with z.open(pkl) as f:
            d = _Unpickler(f, lambda key: z.read(f"{root}data/{key}")).load()
    return d["state"] if "state" in d else d["state_dict"]


# --------------------------------------------------------------------------- building a model

def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _download(url: str, dest: Path, sha: str, progress) -> None:
    """Download to dest, picking up a half finished file where it stopped."""
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "MyDJ"})
    if have:
        req.add_header("Range", f"bytes={have}-")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            if r.status != 206:
                have = 0
            total = have + int(r.headers.get("Content-Length") or 0)
            done, told = have, have
            with part.open("ab" if have else "wb") as f:
                while block := r.read(1 << 18):
                    f.write(block)
                    done += len(block)
                    if progress and (done - told >= 4 << 20 or done == total):
                        told = done
                        progress(f"{done / 1e6:.0f} of {total / 1e6:.0f} MB")
    except urllib.error.HTTPError as e:
        if e.code != 416:            # 416: nothing left to ask for, the check below decides
            raise
    if _sha256(part) != sha:
        part.unlink(missing_ok=True)
        raise OSError("the download was damaged")
    part.replace(dest)


def _checkpoint(name: str, progress) -> tuple[Path, bool]:
    """The authors' checkpoint, and whether it is ours to delete afterwards. An earlier MyDJ had
    PyTorch download the same file: that copy is used when it is still there."""
    filename, url, sha = CHECKPOINTS[name]
    cache = os.environ.get("TORCH_HOME") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "torch"
    old = Path(cache) / "hub" / "checkpoints" / filename
    if old.is_file() and _sha256(old) == sha:
        return old, False
    new = models_dir() / filename
    if not (new.is_file() and _sha256(new) == sha):
        _download(url, new, sha, progress)
    return new, True


def is_built(name: str) -> bool:
    d = models_dir()
    graph, weights = d / f"{name}.onnx", d / f"{name}.bin"
    try:
        size = json.loads((DATA / f"{name}.weights.json").read_text(encoding="utf-8"))["size"]
        return weights.stat().st_size == size and graph.read_bytes() == (DATA / f"{name}.onnx").read_bytes()
    except OSError:
        return False


def build(name: str, progress=None) -> Path:
    """The model ready to load, made first if it is not there yet (this can download it)."""
    d = models_dir()
    graph = d / f"{name}.onnx"
    if is_built(name):
        return graph
    spec = json.loads((DATA / f"{name}.weights.json").read_text(encoding="utf-8"))
    ours = False
    if name == "genre":
        from . import genrenet
        state = genrenet._data()
        if state is None:
            raise OSError("the genre network's weights are missing")
    else:
        source, ours = _checkpoint(name, progress)
        state = read_checkpoint(source)
    tag = f".{os.getpid()}.{threading.get_ident()}.tmp"
    tmp = d / f"{name}.bin{tag}"
    try:
        with tmp.open("wb") as f:
            for key, dtype, shape, offset, transpose in spec["tensors"]:
                a = np.asarray(state[key], dtype=dtype)
                a = a.T if transpose else a
                if list(a.shape) != shape:
                    raise ValueError(f"{name}: {key} has shape {a.shape}, expected {shape}")
                f.seek(offset)
                f.write(np.ascontiguousarray(a).tobytes())
            f.truncate(spec["size"])
        # The graph goes last: its presence says the model is complete (the app checks for it).
        graph.unlink(missing_ok=True)
        tmp.replace(d / f"{name}.bin")
        tmp = d / f"{name}.onnx{tag}"
        tmp.write_bytes((DATA / f"{name}.onnx").read_bytes())
        tmp.replace(graph)
    finally:
        tmp.unlink(missing_ok=True)
    if ours:
        source.unlink(missing_ok=True)        # its weights are in the .bin now
    return graph


# --------------------------------------------------------------------------- sessions

_sessions: dict[str, tuple[int, object]] = {}
TIGHT_GB = 6.0     # with less memory left than this, the models take turns
step = None        # the helper sets this: step(stage, done, total, device), called as the work moves on


def _step(stage: str, done: int = 0, total: int = 0, device: str = "") -> None:
    if step is not None:
        step(stage, done, total, device)


def _device(model) -> str:
    return "cpu" if model.get_providers()[0] == "CPUExecutionProvider" else "gpu"


def _gpu_provider() -> tuple[str, dict] | None:
    """The graphics provider, in the AI helper only: a GPU fault poisons the process it happens in."""
    if os.environ.get("MYDJ_GPU_WORKER") != "1" or os.environ.get("MYDJ_GPU", "1") == "0":
        return None
    import onnxruntime as ort

    from . import hardware

    have = ort.get_available_providers()
    if "DmlExecutionProvider" in have:
        cards = hardware.adapters()
        if cards:            # named outright: Windows' own preference can point at the integrated chip
            return "DmlExecutionProvider", {"device_id": str(cards[0].index)}
        # The fastest card, not the first one: on a laptop the first is usually the integrated one.
        return "DmlExecutionProvider", {"performance_preference": "high_performance", "device_filter": "gpu"}
    if "CoreMLExecutionProvider" in have:
        return "CoreMLExecutionProvider", {"ModelFormat": "MLProgram", "MLComputeUnits": "ALL"}
    return None


def _open(path: Path, threads: int, provider: tuple[str, dict] | None):
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.log_severity_level = 3
    # The arena keeps every buffer it ever took: htdemucs held 8.2 GB with it and 3.1 GB without,
    # at the same speed and with the same output (measured 2026-12-31, 6 threads).
    so.enable_cpu_mem_arena = False
    so.intra_op_num_threads = max(1, threads)
    # Waiting threads sleep instead of spinning: as fast, and the music keeps those cycles.
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    if provider is not None and provider[0] == "DmlExecutionProvider":
        so.enable_mem_pattern = False
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # With graph fusion on, DirectML returns garbage for htdemucs.
        so.add_session_config_entry("ep.dml.disable_graph_fusion", "1")
    providers = ([provider] if provider else []) + ["CPUExecutionProvider"]
    # Without its own fallback, which would quietly run on the CPU and print into the protocol.
    return ort.InferenceSession(str(path), so, providers=providers, enable_fallback=0)


def _probe(name: str) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(1)
    shapes = {"htdemucs": {"mix": (1, 2, SEG), "mag": (1, 4, NFFT // 2, SEG // HOP + 1)},
              "beat": {"spect": (1, BEAT_CHUNK, 128)}}[name]
    return {k: (rng.standard_normal(s) * 0.3).astype(np.float32) for k, s in shapes.items()}


def _checked() -> tuple[Path, dict]:
    note = models_dir() / "gpu-check.json"
    try:
        seen = json.loads(note.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    return note, seen if isinstance(seen, dict) else {}


def _check_key(name: str) -> str:
    import onnxruntime as ort

    from . import hardware

    cards = hardware.adapters()
    # The card that is used and its driver: another card or a new driver is checked again.
    card = [cards[0].name, cards[0].driver] if cards else [*hardware.gpu_names()]
    return "|".join([name, ort.__version__, *card, str((DATA / f"{name}.onnx").stat().st_size)])


def _open_checked(name: str, path: Path, threads: int, provider: tuple[str, dict]):
    """The model on the graphics card, or None if the card does not compute what the CPU computes.
    A driver or card that gets it wrong returns plausible noise, not an error. Asked once per card,
    driver and runtime, then remembered. The CPU goes first and is let go again before the card
    loads the model: side by side the two took 7.9 GB."""
    key, want = _check_key(name), None
    seen = _checked()[1]
    if key not in seen:
        _step("check", 0, 2, "cpu")
        want = _open(path, threads, None).run(None, _probe(name))
    if seen.get(key) is False:
        s = None
    else:
        _step("load", 0, 0, "gpu")
        try:
            s = _open(path, threads, provider)
        except Exception as e:  # noqa: BLE001 - Windows and DirectML may count the cards differently
            if "device_id" not in provider[1] or out_of_memory(e):
                raise
            print(f"Card {provider[1]['device_id']} did not open, asking Windows for its fastest: {str(e)[:200]}", file=sys.stderr, flush=True)
            s = _open(path, threads, (provider[0], {"performance_preference": "high_performance", "device_filter": "gpu"}))
        if want is not None:
            _step("check", 1, 2, "gpu")
            got = s.run(None, _probe(name))
            good = all(np.isfinite(a).all() and
                       float(np.sum((a - b) ** 2)) <= 1e-3 * float(np.sum(b ** 2)) + 1e-9
                       for a, b in zip(got, want))
            note, seen = _checked()
            seen[key] = good
            note.write_text(json.dumps(seen, indent=1), encoding="utf-8")
            s = s if good else None
    if s is None:
        print(f"The graphics card computes {name} wrongly; the CPU does it", file=sys.stderr, flush=True)
    return s


_NO_MEMORY = ("8007000e", "not enough memory", "bad allocation", "bad_alloc", "failed to allocate", "unable to allocate",
              "out of memory", "insufficient memory", "memory allocation", "paging file", "no_memory", "8876017c")


def out_of_memory(e) -> bool:
    """Whether an error (or the text of one) says that memory ran out, not that something is broken."""
    if isinstance(e, MemoryError):
        return True
    if isinstance(e, OSError) and (e.errno == 12 or getattr(e, "winerror", None) in (8, 14, 1455)):
        return True
    text = str(e).lower()
    return any(k in text for k in _NO_MEMORY)


def session(name: str, threads: int = 0):
    """A loaded model. Kept until free(); a CPU session is reopened when the thread count changes."""
    from . import hardware

    threads = threads or hardware.ai_threads()
    if name in _sessions:
        had, s = _sessions[name]
        if had == threads or s.get_providers()[0] != "CPUExecutionProvider":
            return s
        del _sessions[name]
    path = build(name, lambda line: _step("download"))
    _step("load")
    left = hardware.commit_free_gb()
    if name != "genre" and left is not None and left < TIGHT_GB:
        free()                   # one model at a time when memory is tight: loading again takes seconds
    provider = None if name == "genre" else _gpu_provider()    # tiny: not worth the card
    s = None
    if provider is not None:
        try:
            s = _open_checked(name, path, threads, provider)
        except Exception as e:  # noqa: BLE001 - an old driver or card: the CPU always works
            s = None
            print(f"The graphics card cannot run {name}: {str(e)[:300]}", file=sys.stderr, flush=True)
            if out_of_memory(e):
                raise                # not the card's fault: the caller decides
    if s is None:
        s = _open(path, threads, None)
    _sessions[name] = (threads, s)
    return s


def free() -> None:
    """Let go of the models and their video memory."""
    _sessions.clear()


# --------------------------------------------------------------------------- stems

def _hann(n: int) -> np.ndarray:
    return (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)


def _stft(y: np.ndarray, n: int, hop: int, threads: int) -> np.ndarray:
    """As torch.stft(center, reflect padding, normalized, periodic Hann): (C, T) -> (C, F, frames)."""
    p = np.pad(y, ((0, 0), (n // 2, n // 2)), mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(p, n, axis=-1)[:, ::hop] * _hann(n)
    return (sfft.rfft(frames, workers=threads) / np.sqrt(n)).astype(np.complex64).transpose(0, 2, 1)


def _istft(z: np.ndarray, n: int, hop: int, length: int, threads: int) -> np.ndarray:
    """The inverse of _stft, (C, F, frames) -> (C, length)."""
    window = _hann(n)
    f = sfft.irfft(z.transpose(0, 2, 1), n=n, workers=threads) * np.sqrt(n).astype(np.float32) * window
    channels, count, _ = f.shape
    out = np.zeros((channels, n + hop * (count - 1)), np.float32)
    env = np.zeros(n + hop * (count - 1), np.float32)
    for t in range(count):
        out[:, t * hop:t * hop + n] += f[:, t]
        env[t * hop:t * hop + n] += window ** 2
    return out[:, n // 2:n // 2 + length] / env[n // 2:n // 2 + length]


def _spec(mix: np.ndarray, threads: int) -> np.ndarray:
    """HTDemucs' spectrogram of one piece (2, SEG), real and imaginary parts as channels."""
    count = int(np.ceil(mix.shape[-1] / HOP))
    pad = HOP // 2 * 3
    y = np.pad(mix, ((0, 0), (pad, pad + count * HOP - mix.shape[-1])), mode="reflect")
    z = _stft(y, NFFT, HOP, threads)[:, :-1, 2:2 + count]
    return np.stack([z.real, z.imag], 1).reshape(1, 4, z.shape[1], count)


def _unspec(o: np.ndarray, length: int, threads: int) -> np.ndarray:
    """(sources, 2 channels x real/imaginary, F, frames) back to waves (sources, 2, length)."""
    sources, _, bins, count = o.shape
    z = o.reshape(sources, 2, 2, bins, count)
    z = (z[:, :, 0] + 1j * z[:, :, 1]).reshape(sources * 2, bins, count)
    z = np.pad(z, ((0, 0), (0, 1), (2, 2)))
    pad = HOP // 2 * 3
    padded = HOP * int(np.ceil(length / HOP)) + 2 * pad
    return _istft(z, NFFT, HOP, padded, threads)[:, pad:pad + length].reshape(sources, 2, length)


def separate(x: np.ndarray, threads: int = 0) -> np.ndarray:
    """Vocals and drums of x (2, n) at 44.1 kHz as (4, n): what demucs.apply_model gives with
    split=True, overlap=0.1 and no shifts."""
    from . import hardware

    threads = threads or hardware.ai_threads()
    model = session("htdemucs", threads)
    ref = x.mean(0)
    mean, std = ref.mean(), ref.std(ddof=1) + 1e-8
    m = ((x - mean) / std).astype(np.float32)
    n = m.shape[1]
    keep = [3, 0]                                   # vocals, drums (drums, bass, other, vocals)
    out, total = np.zeros((2, 2, n), np.float32), np.zeros(n, np.float32)
    weight = np.concatenate([np.arange(1, SEG // 2 + 1), np.arange(SEG - SEG // 2, 0, -1)]).astype(np.float32)
    weight /= weight.max()
    offsets, device = range(0, n, int((1 - OVERLAP) * SEG)), _device(model)
    for k, off in enumerate(offsets):
        _step("run", k, len(offsets), device)
        length = min(n - off, SEG)
        start = off - (SEG - length) // 2           # a short last piece is centred on real audio
        a, b = max(0, start), min(n, start + SEG)
        piece = np.pad(m[:, a:b], ((0, 0), (a - start, start + SEG - b)))
        spec, wave = model.run(None, {"mix": piece[None], "mag": _spec(piece, threads)})
        y = wave[0][keep] + _unspec(spec[0][keep], SEG, threads)
        cut = (SEG - length) // 2
        out[..., off:off + length] += weight[:length] * y[..., cut:cut + length]
        total[off:off + length] += weight[:length]
    out = out / total * std + mean
    return np.concatenate([out[0], out[1]]).astype(np.float32)


# --------------------------------------------------------------------------- beats

def _log_mel(mono: np.ndarray, threads: int) -> np.ndarray:
    """Beat This!'s input: torchaudio's MelSpectrogram (Slaney scale, magnitude), then log."""
    import librosa

    bank = librosa.filters.mel(sr=BEAT_SR, n_fft=BEAT_FFT, n_mels=128, fmin=30, fmax=11000,
                               htk=False, norm=None, dtype=np.float32)
    mag = np.abs(_stft(mono[None], BEAT_FFT, BEAT_HOP, threads)[0])
    return np.log1p(1000 * (mag.T @ bank.T)).astype(np.float32)


def _peaks(logits: np.ndarray) -> np.ndarray:
    """Times of the maxima within 70 ms that are more likely than not (beat_this' "minimal")."""
    top = maximum_filter1d(logits, 7, mode="constant", cval=-np.inf)
    out: list[float] = []
    count = 0
    for i in np.flatnonzero((logits == top) & (logits > 0)):
        if out and i - out[-1] <= 1:         # neighbouring frames are one peak, at their mean
            count += 1
            out[-1] += (i - out[-1]) / count
        else:
            out.append(float(i))
            count = 1
    return np.array(out) / (BEAT_SR / BEAT_HOP)


def beats(mono: np.ndarray, sr: int = SR, threads: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Beat and downbeat times in seconds."""
    import soxr

    from . import hardware

    threads = threads or hardware.ai_threads()
    model = session("beat", threads)
    y = soxr.resample(mono, in_rate=sr, out_rate=BEAT_SR).astype(np.float32)
    spect = _log_mel(y, threads)
    n, size, border = len(spect), BEAT_CHUNK, BEAT_BORDER
    starts = np.arange(-border, n - border, size - 2 * border)
    if n > size - 2 * border:
        starts[-1] = n - (size - border)
    logits = [np.full(n, -1000, np.float32), np.full(n, -1000, np.float32)]
    for k, s in enumerate(reversed(list(starts))):         # earlier pieces overwrite later ones
        _step("run", k, len(starts), _device(model))
        piece = spect[max(s, 0):min(s + size, n)]
        piece = np.pad(piece, ((max(0, -s), max(0, min(border, s + size - n))), (0, 0)))
        for total, got in zip(logits, model.run(None, {"spect": piece[None]})):
            got = got[0][border:-border]
            total[s + border:s + border + len(got)] = got[:n - s - border]
    beat, down = _peaks(logits[0]), _peaks(logits[1])
    if len(beat):
        down = np.unique([beat[np.argmin(np.abs(beat - d))] for d in down])
    return beat, down


# --------------------------------------------------------------------------- genre

def genre(mels: np.ndarray) -> np.ndarray:
    """The genre network's 256 numbers for mel pieces (pieces, bands, frames), averaged."""
    return session("genre").run(None, {"mel": mels})[0]
