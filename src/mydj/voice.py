"""Spoken announcements: text in, a short voice clip out, ready for the deck to play over the mix.

Providers:
- edge: Microsoft's online neural voices (the ones Edge reads aloud with), in every language
  the service has (voices() lists them). The default. Text in Cyrillic, given to a voice whose
  language is not written in Cyrillic, goes to the Cyrillic voice instead (Bulgarian unless
  chosen otherwise). If the service cannot be reached, the Windows voice speaks instead, but
  only for text it can read: never Cyrillic, which it only spells out as symbols.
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
import sys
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

OWN_VOICE = "Mac voice" if sys.platform == "darwin" else "Windows voice"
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


def is_cyrillic(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(bool(CYRILLIC.match(c)) for c in letters) / len(letters) > 0.3


is_bulgarian = is_cyrillic   # the older name, kept for callers outside this file

# Edge voice names: language, optional script or dialect parts, region, then the name, e.g.
# en-US-AndrewNeural, sr-Latn-RS-NicholasNeural, zh-CN-liaoning-XiaobeiNeural.
VOICE_NAME = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2,10}){1,3}-[A-Za-z]+Neural")
# Languages Edge speaks that are written in Cyrillic (Serbian only without "Latn").
CYRILLIC_LANGS = {"bg", "ru", "uk", "mk", "sr", "kk", "mn", "be", "tg", "ky"}


def _valid(v: str) -> bool:
    return bool(VOICE_NAME.fullmatch(v))


def _reads_cyrillic(v: str) -> bool:
    lang = v.split("-")[0]
    return lang in CYRILLIC_LANGS and "-Latn-" not in v


def _gender(v: str) -> str:
    """A voice's gender from the saved voice list (or the built-in one), "" when unknown."""
    try:
        for x in json.loads(_voices_file().read_text(encoding="utf-8")).get("voices", []):
            if x.get("id") == v:
                return str(x.get("gender") or "")
    except (OSError, ValueError):
        pass
    return next((g for n, g in FALLBACK_VOICES if n == v), "")


def edge_voice(a: dict, cyrillic: bool) -> str:
    """The Edge voice for this text: the one chosen in Settings. Only when the text is Cyrillic
    and that voice's language is not written in Cyrillic (it would spell the letters out) does a
    Bulgarian voice of the same gender read it instead. A name that is not an Edge voice name
    falls back to MyDJ's default. Older callers sent voice_en and voice_bg; those still work."""
    main = str(a.get("edge_voice") or a.get("voice_en") or "")
    main = main if _valid(main) else EDGE_DEFAULT["en"]
    if not cyrillic or _reads_cyrillic(main):
        return main
    alt = str(a.get("cyrillic_voice") or a.get("voice_bg") or "")
    if _valid(alt) and _reads_cyrillic(alt):
        return alt
    return "bg-BG-KalinaNeural" if _gender(main).lower() == "female" else "bg-BG-BorislavNeural"


def _prosody(a: dict) -> tuple[str, str]:
    """Speed (percent) and pitch (Hz) as Edge wants them, kept to a range that still sounds human."""
    def num(k: str) -> int:
        try:
            return max(-50, min(50, int(a.get(k) or 0)))
        except (TypeError, ValueError):
            return 0
    return f"{num('rate'):+d}%", f"{num('pitch'):+d}Hz"


async def _edge_stream(text: str, voice: str, rate: str, pitch: str) -> bytes:
    import edge_tts

    data = bytearray()
    async for chunk in edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).stream():
        if chunk["type"] == "audio":
            data += chunk["data"]
    if not data:
        raise RuntimeError("The online voice sent no audio")
    return bytes(data)


def _edge(text: str, voice: str, rate: str = "+0%", pitch: str = "+0Hz") -> bytes:
    try:
        return asyncio.run(asyncio.wait_for(_edge_stream(text, voice, rate, pitch), timeout=20))
    except Exception as e:  # noqa: BLE001 - any failure: offline, blocked, service change
        raise RuntimeError(f"The online voice could not be reached ({type(e).__name__})") from None


# --------------------------------------------------------------------------- the voice list

VOICES_MAX_AGE_S = 14 * 24 * 3600
# Used only when the service has never been reached from this PC: the voices MyDJ shipped with.
FALLBACK_VOICES = [
    ("en-US-AndrewNeural", "Male"), ("en-US-AndrewMultilingualNeural", "Male"), ("en-US-BrianNeural", "Male"),
    ("en-US-ChristopherNeural", "Male"), ("en-US-GuyNeural", "Male"), ("en-US-AvaNeural", "Female"),
    ("en-US-EmmaNeural", "Female"), ("en-US-JennyNeural", "Female"), ("en-US-AriaNeural", "Female"),
    ("en-GB-RyanNeural", "Male"), ("en-GB-ThomasNeural", "Male"), ("en-GB-SoniaNeural", "Female"),
    ("en-GB-LibbyNeural", "Female"), ("bg-BG-BorislavNeural", "Male"), ("bg-BG-KalinaNeural", "Female"),
]


def _voices_file() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "MyDJ" / "voices.json"


def _shape(v: dict) -> dict | None:
    name = str(v.get("ShortName") or "")
    if not _valid(name):
        return None
    tag = v.get("VoiceTag") or {}
    return {
        "id": name,
        "locale": str(v.get("Locale") or name.rsplit("-", 1)[0]),
        "gender": str(v.get("Gender") or ""),
        "multilingual": "Multilingual" in name,
        "styles": [str(s) for s in (tag.get("VoicePersonalities") or [])][:4],
    }


def voices(refresh: bool = False) -> dict:
    """Every Edge voice, as [{id, locale, gender, multilingual, styles}]. Fetched from the
    service at most every two weeks and kept on disk, so the menu works offline too.
    `source` says where the list came from: online, saved or builtin."""
    f = _voices_file()
    saved = None
    try:
        saved = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    fresh = saved and time.time() - float(saved.get("at", 0)) < VOICES_MAX_AGE_S
    if saved and fresh and not refresh:
        return {"voices": saved["voices"], "source": "saved"}
    try:
        import edge_tts
        got = asyncio.run(asyncio.wait_for(edge_tts.list_voices(), timeout=15))
        out = sorted((s for s in map(_shape, got) if s), key=lambda s: s["id"])
        if not out:
            raise RuntimeError("empty voice list")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"at": time.time(), "voices": out}), encoding="utf-8")
        return {"voices": out, "source": "online"}
    except Exception:  # noqa: BLE001 - offline or the service changed: use what we have
        if saved and saved.get("voices"):
            return {"voices": saved["voices"], "source": "saved"}
        return {"voices": [{"id": n, "locale": n.rsplit("-", 1)[0], "gender": g,
                            "multilingual": "Multilingual" in n, "styles": []} for n, g in FALLBACK_VOICES],
                "source": "builtin"}


def _offline_voice(text: str, voice: str) -> bytes:
    """The computer's own voice: always there, no internet."""
    if sys.platform != "darwin":
        return _sapi(text, voice)
    with tempfile.TemporaryDirectory(prefix="mydj-voice-") as d:
        wav = Path(d) / "say.wav"
        r = subprocess.run(["say", "-o", str(wav), "--data-format=LEI16@22050", "-f", "-", *(["-v", voice] if voice else [])],
                           input=text.encode("utf-8"), capture_output=True, timeout=60)
        if r.returncode != 0 or not wav.exists():
            raise RuntimeError(f"The {OWN_VOICE} did not speak")
        return wav.read_bytes()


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
            raise RuntimeError(f"The {OWN_VOICE} did not speak")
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
    cyrillic = is_cyrillic(text)
    note = ""
    if provider in ("elevenlabs", "azure"):
        note = f"The {provider} voice is not wired yet, so the online Edge voice spoke."
        provider, voice = "edge", ""
    if provider == "edge":
        v = edge_voice(a, cyrillic)
        rate, pitch = _prosody(a)
        try:
            data = _edge(text, v, rate, pitch)
        except RuntimeError as e:
            if cyrillic:
                raise RuntimeError(f"{e}. The {OWN_VOICE} cannot read Cyrillic, so nothing was said") from None
            data = _offline_voice(text, "")
            note = (note + " " if note else "") + f"{e}, so the {OWN_VOICE} spoke."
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
        if cyrillic:
            raise RuntimeError(f"The {OWN_VOICE} cannot read Cyrillic: pick the Microsoft online voices in Settings")
        data = _offline_voice(text, voice)
    y = _level(_decode(data))
    out_dir.mkdir(parents=True, exist_ok=True)
    f = out_dir / f"voice_{int(time.time() * 1000)}_{os.getpid()}.f32"
    y.tofile(f)
    return {"path": str(f), "seconds": round(len(y) / RATE, 2), "note": note, "voice": voice or provider}
