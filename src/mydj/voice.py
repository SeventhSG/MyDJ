"""Spoken announcements: text in, a short voice clip out, ready for the deck to play over the mix.

Providers:
- edge: Microsoft's online neural voices (the ones Edge reads aloud with). The default. Text in
  Cyrillic gets a Bulgarian voice on its own. If the service cannot be reached, the Windows
  voice speaks instead, but never Bulgarian with an English voice: that only spells out symbols.
- windows: the Windows voice (System.Speech). Offline, always there, English on most PCs.
- openai, custom: any server that speaks the OpenAI /v1/audio/speech format.
ElevenLabs and Azure are not wired yet: they use the Edge voice for now, and the reply says so.

The clip is written like a deck chunk (raw float32 stereo at 44.1 kHz), loudness matched to the
mix, and the app deletes it after loading it.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

RATE = 44_100
TARGET_LUFS = -15.0
NO_WINDOW = 0x08000000

# Text comes in on stdin and the voice name as an argument, never inside the script itself.
SAPI = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$want = $args[1]
$picked = $false
if ($want) { try { $s.SelectVoice($want); $picked = $true } catch {} }
if (-not $picked) { try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Male) } catch {} }
$s.Rate = 1
$s.SetOutputToWaveFile($args[0])
$t = [Console]::In.ReadToEnd()
$s.Speak($t)
$s.Dispose()
"""

OPENAI_URL = "https://api.openai.com/v1/audio/speech"
EDGE_DEFAULT = {"en": "en-US-AndrewNeural", "bg": "bg-BG-BorislavNeural"}
CYRILLIC = re.compile(r"[\u0400-\u04ff]")
URL = re.compile(r"(https?://|www\.)\S+", re.I)
# Letters, digits, spaces and the punctuation a voice turns into pauses. Everything else (emoji,
# markdown, brackets, slashes) would be read out as a symbol name, or spelled.
UNSPEAKABLE = re.compile(r"[^\w\s.,!?;:'\"()%&\-]", re.UNICODE)


def clean(text: str) -> str:
    """Text as a voice should hear it: no links, emoji or markup, one line."""
    text = URL.sub(" ", str(text))
    text = re.sub(r"[*_#`~>|\[\]{}<>]+", " ", text)
    text = UNSPEAKABLE.sub(" ", text)
    text = re.sub(r"(^|\s)-+(?=\s|$)|\s*-{2,}\s*", ", ", text)   # dashes on their own are pauses
    text = re.sub(r"\s*,(\s*,)+", ",", text)                         # no doubled pauses
    text = re.sub(r"([.!?;:])\s*,", r"\1", text)                     # a sentence end is pause enough
    text = " ".join(text.split()).strip(" ,")
    return text[:400]


def is_bulgarian(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(bool(CYRILLIC.match(c)) for c in letters) / len(letters) > 0.3


def edge_voice(a: dict, bulgarian: bool) -> str:
    """The Edge voice for this text: the Bulgarian one for Cyrillic, the English one otherwise.
    A name that is not an Edge voice name falls back to MyDJ's default for that language."""
    lang = "bg" if bulgarian else "en"
    v = str(a.get(f"voice_{lang}") or "")
    ok = re.fullmatch(r"[a-z]{2,3}-[A-Z]{2}-\w+Neural", v) and v.startswith(lang + "-")
    return v if ok else EDGE_DEFAULT[lang]


async def _edge_stream(text: str, voice: str) -> bytes:
    import edge_tts

    data = bytearray()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk["type"] == "audio":
            data += chunk["data"]
    if not data:
        raise RuntimeError("The online voice sent no audio")
    return bytes(data)


def _edge(text: str, voice: str) -> bytes:
    try:
        return asyncio.run(asyncio.wait_for(_edge_stream(text, voice), timeout=20))
    except Exception as e:  # noqa: BLE001 - any failure: offline, blocked, service change
        raise RuntimeError(f"The online voice could not be reached ({type(e).__name__})") from None


def _sapi(text: str, voice: str) -> bytes:
    with tempfile.TemporaryDirectory(prefix="mydj-voice-") as d:
        script = Path(d) / "say.ps1"
        script.write_text(SAPI, encoding="utf-8")
        wav = Path(d) / "say.wav"
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(script), str(wav), voice or ""],
            input=text.encode("utf-8"), capture_output=True, timeout=60, creationflags=NO_WINDOW,
        )
        if r.returncode != 0 or not wav.exists():
            raise RuntimeError("The Windows voice did not speak")
        return wav.read_bytes()


class _Refuse(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the API key to wherever it points: refuse it instead."""
    def redirect_request(self, *a, **k):
        return None


_NO_REDIRECTS = urllib.request.build_opener(_Refuse)


def _openai(text: str, voice: str, endpoint: str, key: str) -> bytes:
    body = json.dumps({"model": "gpt-4o-mini-tts", "input": text, "voice": voice or "onyx",
                       "response_format": "wav"}).encode()
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with _NO_REDIRECTS.open(req, timeout=25) as r:
            return r.read(20_000_000)
    except urllib.error.HTTPError as e:
        # The status only: the body could echo the request, key included.
        raise RuntimeError(f"The voice server said {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"Could not reach the voice server ({type(e).__name__})") from None


def _decode(data: bytes) -> np.ndarray:
    import soundfile as sf
    from scipy.signal import resample_poly

    y, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    y = y[:, :2]
    if sr != RATE:
        g = np.gcd(int(sr), RATE)
        y = resample_poly(y, RATE // g, int(sr) // g, axis=0).astype(np.float32)
    return y


def _level(y: np.ndarray) -> np.ndarray:
    try:
        import pyloudnorm as pyln

        lufs = pyln.Meter(RATE).integrated_loudness(y)
        if np.isfinite(lufs):
            y = y * np.float32(10 ** ((TARGET_LUFS - lufs) / 20))
    except Exception:  # noqa: BLE001 - too short to measure: keep the level it came with
        pass
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak > 0.95:
        y = y * np.float32(0.95 / peak)
    # 10 ms fades, so the clip never clicks in or out.
    n = min(441, len(y) // 2)
    if n:
        ramp = np.linspace(0, 1, n, dtype=np.float32)[:, None]
        y[:n] *= ramp
        y[-n:] *= ramp[::-1]
    return y.astype(np.float32)


def say(a: dict, out_dir: Path) -> dict:
    text = clean(a.get("text", ""))
    if not re.search(r"\w", text):
        raise ValueError("Nothing to say")
    provider = str(a.get("provider") or "edge")
    voice = str(a.get("voice") or "")[:80]
    bulgarian = is_bulgarian(text)
    note = ""
    if provider in ("elevenlabs", "azure"):
        note = f"The {provider} voice is not wired yet, so the online Edge voice spoke."
        provider, voice = "edge", ""
    if provider == "edge":
        v = edge_voice(a, bulgarian)
        try:
            data = _edge(text, v)
        except RuntimeError as e:
            if bulgarian:
                raise RuntimeError(f"{e}. The Windows voice cannot read Bulgarian, so nothing was said") from None
            data = _sapi(text, "")
            note = (note + " " if note else "") + f"{e}, so the Windows voice spoke."
        else:
            note = note or ""
            voice = v
    elif provider == "openai":
        data = _openai(text, voice, OPENAI_URL, str(a.get("key") or ""))
    elif provider == "custom":
        endpoint = str(a.get("endpoint") or "")
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError("Set the custom voice server's address in Settings first")
        data = _openai(text, voice, endpoint, str(a.get("key") or ""))
    else:
        if bulgarian:
            raise RuntimeError("The Windows voice cannot read Bulgarian: pick the Edge voice in Settings")
        data = _sapi(text, voice)
    y = _level(_decode(data))
    out_dir.mkdir(parents=True, exist_ok=True)
    f = out_dir / f"voice_{int(time.time() * 1000)}_{os.getpid()}.f32"
    y.tofile(f)
    return {"path": str(f), "seconds": round(len(y) / RATE, 2), "note": note, "voice": voice or provider}
