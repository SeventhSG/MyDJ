"""A small network that hears a song's genre (data/genre_net.npz, trained by tools/genre_net.py).

It listens to three 30 second pieces and gives 256 numbers (the embedding). genre.features caches
those next to the stems, and label() turns them, the voice and kick measures and the language into
one of MyDJ's genres. Trained on the Free Music Archive, then fitted on hand labelled songs.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np

SR, HOP, BANDS, FRAMES = 22050, 1024, 96, 640
SPOTS = (0.2, 0.4, 0.6)          # where in the song it listens
CLUES = ("vox_onsets", "vox_peak", "vox_flat", "vox_share", "centroid_khz", "kick_on_beat")
LANGS = ("bg", "tr", "el", "en")


@cache
def _data() -> dict | None:
    f = Path(__file__).parent / "data" / "genre_net.npz"
    try:
        with np.load(f, allow_pickle=False) as z:
            return {k: z[k] for k in z.files}
    except (OSError, ValueError):
        return None


@cache
def _net():
    import torch
    from torch import nn

    def block(i, o):
        return nn.Sequential(nn.Conv2d(i, o, 3, 2, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU(),
                             nn.Conv2d(o, o, 3, 1, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU())

    net = nn.ModuleDict({"bn": nn.BatchNorm1d(BANDS), "p": nn.Linear(512, 256),
                         "f": nn.Sequential(block(1, 32), block(32, 64), block(64, 128), block(128, 256))})
    net.load_state_dict({k[4:]: torch.from_numpy(v.astype(np.float32) if v.dtype == np.float16 else v)
                         for k, v in _data().items() if k.startswith("net.")})
    return net.eval()


def _mel(x: np.ndarray) -> np.ndarray:
    import librosa

    S = np.abs(librosa.stft(x, n_fft=2048, hop_length=HOP)) ** 2
    M = np.log10(librosa.filters.mel(sr=SR, n_fft=2048, n_mels=BANDS) @ S + 1e-6)[:, :FRAMES]
    return np.pad(M, ((0, 0), (0, FRAMES - M.shape[1])), mode="edge").astype(np.float32)


def embed(mono: np.ndarray) -> list[float] | None:
    """The embedding of a whole song (mono samples at SR), or None without the model."""
    if _data() is None or len(mono) < 5 * SR:
        return None
    import torch

    n = 30 * SR
    pieces = [mono[int(len(mono) * q):int(len(mono) * q) + n] for q in SPOTS]
    x = torch.from_numpy(np.stack([_mel(p) for p in pieces]))
    net = _net()
    with torch.no_grad():
        h = net["f"](net["bn"](x)[:, None]).mean(2)
        z = torch.relu(net["p"](torch.cat([h.mean(2), h.amax(2)], 1))).mean(0)
    return [round(float(v), 3) for v in z]


def label(d: dict, lang: str) -> str | None:
    """The genre from a song's cached numbers (genre.features), or None when they are not there."""
    m = _data()
    if m is None or not d.get("emb"):
        return None
    x = np.array(list(d["emb"]) + [d.get(k) or 0.0 for k in CLUES] + [float(lang == k) for k in LANGS])
    if len(x) != len(m["mean"]):
        return None
    return str(m["genres"][int(np.argmax(m["coef"] @ ((x - m["mean"]) / m["scale"]) + m["bias"]))])


def alike(embs: list) -> np.ndarray:
    """How alike songs sound, from their embeddings: 1 the same, 0 unrelated, below 0 opposite.
    A pair with a missing embedding gets NaN."""
    m, n = _data(), len(embs)
    out = np.full((n, n), np.nan)
    ok = [i for i, e in enumerate(embs) if m is not None and e and len(e) == 256]
    if ok:
        x = np.array([embs[i] for i in ok], float) - m["mean"][:256]
        x /= np.linalg.norm(x, axis=1, keepdims=True) + 1e-9
        out[np.ix_(ok, ok)] = x @ x.T
    return out
