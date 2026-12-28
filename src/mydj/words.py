"""The words in each song, so a transition can loop one of A's words and land on B's same word.

Transcription runs once per song on its vocal stem (faster-whisper "small", on the CPU, word
timestamps, the language detected per stretch so Bulgarian, Turkish and English can mix) and
is cached next to the stems. Planning only ever reads that cache: a song without one simply
gets no word matches.

Matching works on a folded spelling: Cyrillic and Turkish letters map to plain Latin letters
("тралала" and "tralala" are the same word, so are "ateş" and "ates"), and short or very
common words are ignored. Two words match when they are the same, nearly the same (one
letter off), or rhyme (the same ending from the second vowel counted from the end).
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import asdict, dataclass

WORDS_VERSION = 1
MODEL = "small"

_FOLD = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a", "ь": "y", "ю": "yu", "я": "ya",
    "ş": "s", "ı": "i", "ğ": "g", "ç": "c", "ö": "o", "ü": "u", "â": "a", "î": "i", "û": "u", "é": "e",
})
VOWELS = set("aeiouy")
# Words too short or too common to make a match worth hearing, in the three languages.
COMMON = {
    "the", "and", "you", "yeah", "your", "that", "this", "with", "for", "but", "not", "are", "was",
    "all", "she", "her", "him", "his", "they", "what", "when", "can", "got", "get", "just", "like",
    "ama", "ben", "sen", "bir", "bu", "ne", "var", "yok", "gibi", "daha", "icin", "beni", "seni",
    "toy", "tya", "nie", "vie", "che", "kak", "kato", "sam", "shte", "tuk", "tam", "nyama", "ima", "mene", "tebe",
}


@dataclass
class Word:
    start: float      # track seconds
    end: float
    text: str         # folded spelling
    prob: float


def fold(text: str) -> str:
    """Lower case, Cyrillic and Turkish letters as plain Latin, letters only."""
    t = text.lower().replace("İ", "i").translate(_FOLD)
    return re.sub(r"[^a-z]", "", t)


def _rhyme(w: str) -> str:
    """The part that rhymes: from the second vowel counted from the end ("maymuna" -> "una")."""
    seen = 0
    for k in range(len(w) - 1, -1, -1):
        if w[k] in VOWELS and (k + 1 == len(w) or w[k + 1] not in VOWELS):
            seen += 1
            if seen == 2:
                return w[k:]
    return w


def similarity(a: str, b: str) -> tuple[float, str]:
    """(0..1, kind): 1.0 same word, 0.8 nearly the same, 0.5 a rhyme, 0 nothing."""
    if len(a) < 3 or len(b) < 3 or a in COMMON or b in COMMON:
        return 0.0, ""
    if a == b:
        return 1.0, "same word"
    if difflib.SequenceMatcher(None, a, b).ratio() >= 0.8:
        return 0.8, "nearly the same word"
    ra, rb = _rhyme(a), _rhyme(b)
    if len(ra) >= 3 and ra == rb:
        return 0.5, "rhyme"
    return 0.0, ""


def best_match(words_a: list[Word], words_b: list[Word]) -> tuple[float, Word | None, Word | None, str]:
    """Best pair (score, word of A, word of B, kind). Later words of A and earlier words of B
    count a little more: the match should sit right at the handover."""
    best = (0.0, None, None, "")
    for i, wa in enumerate(words_a):
        for j, wb in enumerate(words_b):
            s, kind = similarity(wa.text, wb.text)
            if not s:
                continue
            s *= (0.85 + 0.15 * (i + 1) / len(words_a)) * (1.0 - 0.1 * j / max(1, len(words_b)))
            s *= min(1.0, 0.5 + 0.5 * min(wa.prob, wb.prob) / 0.6)    # a word Whisper is unsure of counts less
            if s > best[0]:
                best = (s, wa, wb, kind)
    return best


def words_in(words: list[Word] | None, t0: float, t1: float) -> list[Word]:
    return [w for w in words or [] if w.start >= t0 - 0.05 and w.end <= t1 + 0.05]


# --------------------------------------------------------------------------- cache

def _cache(ta):
    from .stems import stems_dir

    return stems_dir() / f"{ta.fingerprint}_words.json"


def load_words(ta) -> list[Word] | None:
    """The song's words if it has been transcribed, else None."""
    f = _cache(ta)
    if not f.exists():
        return None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("version") != WORDS_VERSION:
            return None
        return [Word(**w) for w in d["words"]]
    except (ValueError, KeyError, TypeError):
        return None


def run_model(model, mono) -> list[list]:
    """[start, end, word, probability] for each word a loaded faster-whisper model hears."""
    segments, _ = model.transcribe(mono, word_timestamps=True, multilingual=True,
                                   vad_filter=True, beam_size=5, condition_on_previous_text=False)
    return [[float(w.start), float(w.end), w.word, float(w.probability)] for s in segments for w in s.words or []]


def transcribe(ta, model=None) -> list[Word]:
    """Transcribe a song's vocal stem (cached). Heavy: run it like stem separation, one song at a time.
    `model` is a CPU model, or a function that loads one, used when no graphics card does it."""
    cached = load_words(ta)
    if cached is not None:
        return cached
    from .stems import vocals_path

    import soundfile as sf
    from scipy.signal import resample_poly

    samples, sr = sf.read(str(vocals_path(ta.path)), dtype="float32", always_2d=True)
    mono = resample_poly(samples.mean(axis=1), 16000, sr)
    # An NVIDIA card does this several times faster, in the AI helper; else the CPU, here.
    from . import gpu

    rows = gpu.words(mono, MODEL)
    if rows is None:
        if callable(model):
            model = model()
        if model is None:
            from faster_whisper import WhisperModel

            model = WhisperModel(MODEL, device="cpu", compute_type="int8")
        rows = run_model(model, mono)
    words = []
    for start, end, text, prob in rows:
        t = fold(text)
        if t:
            words.append(Word(round(float(start), 3), round(float(end), 3), t, round(float(prob), 3)))
    f = _cache(ta)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": WORDS_VERSION, "model": MODEL, "words": [asdict(w) for w in words]},
                              ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)
    return words
