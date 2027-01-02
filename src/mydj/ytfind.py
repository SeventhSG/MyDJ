"""One song on YouTube, from what somebody typed or from a link they pasted.

`find` puts the version people mean first: the official audio or video, not a live take, a sped up
copy, a cover or an hour-long loop, unless the words ask for one. `video` looks one id up. Both read
names and lengths only and download nothing. `video_id` is the only way from a link to a video: it
takes the 11 characters out and nothing else of the link is ever used again.
"""

from __future__ import annotations

import difflib
import functools
import math
import re
import time
import unicodedata
import urllib.parse

from . import ytsource

MOST_SECONDS = 600          # an addon never downloads anything longer
MOST_BYTES = 40_000_000     # ten minutes of the best MP3 are 24 MB
LEAST_SECONDS = 45          # teasers and Shorts are not the song
READ = 15                   # results read from YouTube for one name

_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def video_id(text: str) -> str | None:
    """The video a YouTube link points at, or None. A playlist, a channel or any other site is None."""
    text = str(text).strip()
    if len(text) > 500 or re.search(r"\s", text):
        return None
    if not re.match(r"https?://", text, re.I):
        text = "https://" + text
    try:
        u = urllib.parse.urlsplit(text)
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    path = [p for p in u.path.split("/") if p]
    vid = ""
    if host in ("youtu.be", "www.youtu.be"):
        vid = path[0] if len(path) == 1 else ""
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        if path == ["watch"]:
            vid = (urllib.parse.parse_qs(u.query).get("v") or [""])[0]
        elif len(path) == 2 and path[0] in ("shorts", "live", "embed", "v"):
            vid = path[1]
    return vid if _ID.fullmatch(vid) else None


# --- comparing names -------------------------------------------------------------------------

_CYR = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k",
        "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h",
        "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a", "ь": "y", "ю": "yu", "я": "ya", "ы": "i", "э": "e", "ё": "yo"}


def fold(text: str) -> str:
    """Lower case Latin letters and digits only: no accents, Cyrillic written out."""
    s = unicodedata.normalize("NFKC", str(text)).lower().replace("ı", "i").replace("$", "s").replace("&", " ")
    s = "".join(_CYR.get(c, c) for c in s)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.replace("'", "").replace("\u2019", "")).split())


@functools.lru_cache(4096)
def _sound(w: str) -> str:
    """One spelling for the ways people type the same Bulgarian or Turkish sound in Latin letters."""
    if not w.isdigit():
        w = re.sub(r"(?<=[a-z])4|4(?=[a-z])", "ch", w)
        w = re.sub(r"(?<=[a-z])6|6(?=[a-z])", "sh", w)
    for a, b in (("sch", "sh"), ("tz", "ts"), ("q", "ya"), ("w", "v"), ("x", "h"), ("ph", "f"), ("ck", "k"),
                 ("j", "zh"), ("y", "i"), ("c", "k"), ("kh", "h"), ("ou", "u")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


@functools.lru_cache(20000)
def _like(a: str, b: str) -> float:
    if a == b:
        return 1.0
    x, y = _sound(a), _sound(b)
    if x == y:
        return 0.98
    if min(len(x), len(y)) < 3:
        return 0.0
    r = difflib.SequenceMatcher(None, x, y, autojunk=False).ratio()
    return r if r >= 0.72 else 0.0


_FILLER = {"the", "a", "an", "by", "ft", "feat", "featuring", "and", "x", "song", "pesen", "na", "ot", "i", "ve", "sarkisi", "vs", "with"}


def _covered(words: list[str], there: list[str]) -> float:
    """How much of what was typed is in a title, typos allowed. Small words count for little."""
    if not words:
        return 0.0
    joined = "".join(there)
    total = got = 0.0
    for w in words:
        weight = 0.25 if w in _FILLER else min(len(w), 6) ** 0.5
        best = max((_like(w, t) for t in there), default=0.0)
        if best < 0.9 and len(w) >= 5 and _sound(w) in _sound(joined):
            best = 0.95                          # "bombok" for "BOM-BOK"
        total += weight
        got += weight * best
    return got / total


# Versions nobody means unless they say so. Matched on folded words.
_OTHER = [re.compile(rf"\b(?:{p})\b") for p in (
    r"live|na zhivo|canli|konser\w*|kontsert\w*|concert|unplugged|akustik|acoustic|performance|perform\w*|session|tour|festival",
    r"sped up|speed up|speed\w* up|spedup|nightcore|fast version|hizli",
    r"slow\w*|reverb\w*|yavas",
    r"karaoke|instrumental\w*|minus|backing track|altyapi",
    r"reaction\w*|reakts\w*|reacts?|tepki",
    r"cover\w*|kavar|by ai|ai version|ai|parodi\w*|parody|piano|guitar|violin|saz|drum\w*|tutorial|lesson|chords|how to|uke\w*|akor\w*|nota\w*|dersi",
    r"remix\w*|rmx|miks|mix\w*|mashup|bootleg|edit|rework|flip|refix|dub|dj set|megamix|potpuri|potpourri",
    r"bass boost\w*|bassboost\w*|8d|16d|loop\w*|1 hour|hours?|saat|saatlik|chasa?",
    r"teaser|trailer|snippet|preview|behind the scenes|making of|kamera arkasi|zad kadar|interview|intervyu|shorts?|tiktok|challenge|dance practice|choreography|zumba|dance video|fancam",
    r"turkish version|english version|spanish version|bulgarian version|arabic version|versiya na|tv version|tv versiya|clean version|full album|album mix|playlist|compilation|top \d+|hits|best of",
)]
_ORIGINAL = re.compile(r"\b(original mix|radio mix|extended mix|club mix|radio edit|radio version|single version|album version|7 mix)\b")
_OFFICIAL = re.compile(r"\b(official|ofitsialn\w*|ofitsialen|resmi)\b")


def _asks_other(words: str) -> list[bool]:
    return [bool(p.search(words)) for p in _OTHER]


def score(query: str, r: dict, rank: int) -> float:
    """How likely one YouTube result is the song somebody typed."""
    q, title, channel = fold(query), fold(r.get("title") or ""), fold(re.sub(r"\s+-\s+Topic$", "", r.get("channel") or ""))
    words = q.split()
    s = 2.2 * _covered(words, (title + " " + channel).split()) - 0.05 * rank
    plain = _ORIGINAL.sub(" ", title)
    for asked, p in zip(_asks_other(q), _OTHER):
        there = bool(p.search(plain))
        if there and not asked:
            s -= 0.7
        elif asked and not there:
            s -= 0.5
    if _OFFICIAL.search(title):
        s += 0.15
    if r.get("verified") or re.search(r" - Topic$", r.get("channel") or ""):
        s += 0.15
    own = _sound(channel.replace(" ", ""))
    if len(own) >= 3 and own in _sound(q.replace(" ", "")):
        s += 0.3                                 # the artist's own channel
    s += 0.13 * math.log10(max(1, r.get("views") or 1))
    secs = r.get("duration") or 0
    if secs < LEAST_SECONDS:
        s -= 1.0
    elif secs < 90 or secs > 480:
        s -= 0.3
    return s


def _cyrillic(q: str) -> str:
    """Latin typing turned back into Cyrillic, for the second try."""
    s = fold(q)
    s = re.sub(r"(?<=[a-z])4|4(?=[a-z])", "ch", s)
    s = re.sub(r"(?<=[a-z])6|6(?=[a-z])", "sh", s)
    for a, b in (("sht", "щ"), ("zh", "ж"), ("ch", "ч"), ("sh", "ш"), ("ts", "ц"), ("tz", "ц"), ("yu", "ю"), ("iu", "ю"), ("ya", "я"),
                 ("ia", "я"), ("q", "я"), ("w", "в"), ("x", "х"), ("j", "ж"), ("c", "ц"), ("y", "й")):
        s = s.replace(a, b)
    back = {v: k for k, v in _CYR.items() if len(v) == 1 and k not in "ъьыэй"}
    return "".join(back.get(c, c) for c in s)


def fits(r: dict) -> bool:
    """Whether an addon may have this one at all: a finished recording of a sensible length."""
    return bool(_ID.fullmatch(str(r.get("id") or ""))) and not r.get("live") and 0 < (r.get("duration") or 0) <= MOST_SECONDS


def _read(query: str) -> list[dict]:
    return ytsource.search(query, READ, full=True)


def _other_tries(q: str) -> list[str]:
    """What to ask YouTube when the words as typed found little: the other alphabet, then without a
    first or last word that may not belong there. Three at most: a guest is waiting."""
    out = [_cyrillic(q) if q.isascii() else fold(q)]
    words = q.split()
    if len(words) >= 4:
        out += [" ".join(words[1:]), " ".join(words[:-1])]
    return [x for x in dict.fromkeys(out) if x and x != q][:3]


_DRESS = {"official", "video", "audio", "music", "lyrics", "lyric", "4k", "hd", "hq", "text", "tekst", "sozleri"}


def _core(r: dict) -> set[str]:
    """The words that make a title this song and no other."""
    words = fold(re.sub(r"[\[(].*?[\])]", " ", r["title"])).split()
    return {_sound(w) for w in words if w not in _FILLER | _DRESS and not re.fullmatch(r"(?:19|20)\d\d", w)}


def _varied(rows: list[dict], n: int) -> list[dict]:
    """The best n, but no more than two uploads of one song while there are others to choose from."""
    groups: list[tuple[set[str], list[dict]]] = []
    front, back = [], []
    for r in rows:
        c = _core(r)
        g = next((g for g in groups if g[0] and c and len(g[0] & c) >= 0.75 * min(len(g[0]), len(c))), None)
        if g is None:
            groups.append(g := (c, []))
        g[1].append(r)
        (front if len(g[1]) <= 2 else back).append(r)
    return (front + back)[:n]


GOOD = 0.72     # how much of the typed words a result needs before nothing else is tried


def find(query: str, n: int = 4) -> list[dict]:
    """The best few matches for a typed song, best first: id, title, channel, duration."""
    q = " ".join("".join(c for c in str(query) if c.isprintable()).split())[:150]
    if not re.search(r"\w", q):
        return []
    words = fold(q).split()
    ranked: dict[str, tuple[float, float, dict]] = {}

    def look(text: str, late: int) -> float:
        for i, r in enumerate(_read(text)):
            if fits(r) and r["id"] not in ranked:
                ranked[r["id"]] = (score(q, r, i + late), _covered(words, fold(f"{r['title']} {r['channel']}").split()), r)
        return max(ranked.values(), key=lambda x: x[0], default=(0.0, 0.0, None))[1]

    had = look(q, 0)
    for other in _other_tries(q):
        if had >= GOOD:
            break
        had = max(had, look(other, 1))
    rows = sorted(ranked.values(), key=lambda x: -x[0])
    # Another song is only worth offering when it has the words too.
    near = [r for _, c, r in rows if c >= min(GOOD, had) * 0.9]
    rest = [r for _, _, r in rows if r not in near]
    n = max(1, min(int(n), 8))
    return [_remember(r) for r in (_varied(near, n) + rest)[:n]]


_seen: dict[str, tuple[float, dict]] = {}      # what YouTube itself said about a video that fits, and when


def _remember(r: dict) -> dict:
    p = _plain(r)
    if len(_seen) > 500:
        _seen.clear()
    _seen[p["id"]] = (time.time(), p)
    return dict(p)


def video(vid: str) -> dict:
    """What one video is: id, title, channel, duration. Raises a sentence for a person when it is
    nothing a set can use: gone, live, or too long."""
    if not _ID.fullmatch(str(vid)):
        raise RuntimeError("That is not a YouTube video.")
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "socket_timeout": 15, "noplaylist": True}
    target = f"https://www.youtube.com/watch?v={vid}"
    at, known = _seen.get(vid, (0.0, None))
    if known and time.time() - at < 3600:      # looked up a moment ago: YouTube takes seconds to say it again
        return dict(known)
    try:
        if hasattr(ytsource, "_extract"):      # uses the YouTube sign-in, if the user has set one
            info = ytsource._extract(opts, target, True)
        else:
            import yt_dlp

            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False) or {}
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(why(e)) from None
    r = {"id": vid, "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"), "duration": info.get("duration"),
         "live": bool(info.get("is_live")) or info.get("live_status") in ("is_live", "is_upcoming", "post_live")}
    if r["live"]:
        raise RuntimeError("That is a live stream, not a song.")
    if not r["duration"]:
        raise RuntimeError("YouTube does not say how long that video is, so it was left alone.")
    if r["duration"] > MOST_SECONDS:
        raise RuntimeError(f"That video is longer than {MOST_SECONDS // 60} minutes.")
    return _remember(r)


def why(e) -> str:
    """YouTube's trouble in one plain sentence, without links or file names."""
    low = str(e).lower()
    if "not a bot" in low or "too many requests" in low or "429" in low:
        return "YouTube is refusing this PC right now and asks to confirm you are not a bot."
    if "confirm your age" in low or "age-restricted" in low or "inappropriate" in low:
        return "YouTube wants a signed-in adult for this video. Pick another version."
    if any(w in low for w in ("private", "unavailable", "removed", "not available", "terminated", "copyright", "members")):
        return "YouTube does not play this video here. Pick another version."
    return "YouTube did not answer. Try again, or pick another version."


def _plain(r: dict) -> dict:
    channel = re.sub(r"\s+-\s+Topic$", "", str(r.get("channel") or ""))
    return {"id": r["id"], "title": str(r.get("title") or "")[:200], "channel": channel[:100], "duration": int(r["duration"])}
