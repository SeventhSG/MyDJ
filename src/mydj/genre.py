"""Automatic genre and vibe for every song, so a set stops mixing things that do not belong together.

Nothing here needs a tag or an online lookup. A song's genre comes from two things MyDJ can
measure on any PC:

  language   the script and letters in the title (Cyrillic: Bulgarian, Turkish letters: Turkish,
             Greek letters: Greek), and the language Whisper hears in the vocal stem when the
             optional transcriber is installed (cached by tools/learn_genres.py)
  style      from the audio and the stems:
               rap     a dense, speech-like voice (many syllable onsets, little sustained pitch)
               dance   a machine-tight four-on-the-floor at house or EDM tempo
               rock    a live, loose drummer, bright guitars, little sub-bass
               chill   soft drums (mood.soft)
               pop     everything else

The genre is the pair: Bulgarian rap, Pop folk (Bulgarian non-rap), Turkish rap, Turkish pop,
Greek, Hip hop, Dance, Rock, Chill, Pop. A genre the user typed on a playlist or a song always
wins over the automatic one.

The vibe (sad, chill, groove, hype) is a separate reading of the same numbers plus the song's
energy and key mode, used by the mood button on the deck.
"""

from __future__ import annotations

import json
import re

import numpy as np

GENRE_VERSION = 1
# Rap vs singing: chroma peakiness of the vocal stem and syllables per sung second. Refit
# 2026-12-18 on 88 songs by known rappers and 28 by known singers: melodic rap (Lil Baby, Don
# Toliver, Travis Scott) sits up to 0.35, so 0.32 called a third of the rap Pop. 0.355 and 3.3
# catch 67 of 88 rappers (was 56) and take 2 of 28 singers (was 1).
RAP_PEAK = 0.355
RAP_ONSETS = 3.3

GENRES = ("Bulgarian rap", "Pop folk", "Turkish rap", "Turkish pop", "Greek", "Hip hop", "Dance", "Rock",
          "Chill", "Pop")
VIBES = ("sad", "chill", "groove", "hype")
# Families: genres in one family mix well; neighbouring families are a small step.
FAMILY = {"Bulgarian rap": "rap", "Turkish rap": "rap", "Hip hop": "rap",
          "Pop folk": "folk", "Turkish pop": "folk", "Greek": "folk",
          "Dance": "club", "Pop": "pop", "Rock": "rock", "Chill": "chill"}
NEAR = {("rap", "pop"), ("pop", "club"), ("pop", "folk"), ("folk", "club"), ("pop", "rock"), ("pop", "chill"),
        ("rock", "chill"), ("rap", "club")}

_CYR = re.compile(r"[Ѐ-ӿ]")
_GRK = re.compile(r"[Ͱ-Ͽ]")
_TUR = re.compile(r"[ğĞışŞİçÇöÖüÜ]")
_LANGS = {"mk": "bg", "ru": "bg", "sr": "bg", "uk": "bg"}      # sung in a language the network files under Bulgarian
_memo: dict[str, dict] = {}
_heard: dict[str, str] = {}      # guesses() by fingerprint


def genre_gap(a: str, b: str) -> int:
    """0 same genre or family, 1 neighbouring families, 2 far apart, -1 when either is unknown."""
    if not a or not b:
        return -1
    if a.strip().lower() == b.strip().lower():
        return 0
    fa, fb = FAMILY.get(_canon(a)), FAMILY.get(_canon(b))
    if fa is None or fb is None:
        return 1                      # a user's own genre names: different, but not known to be far
    if fa == fb:
        return 0
    return 1 if (fa, fb) in NEAR or (fb, fa) in NEAR else 2


def _canon(g: str) -> str:
    low = g.strip().lower()
    for name in GENRES:
        if name.lower() == low:
            return name
    alias = {"rap": "Hip hop", "hip-hop": "Hip hop", "trap": "Hip hop", "chalga": "Pop folk", "popfolk": "Pop folk",
             "pop-folk": "Pop folk", "house": "Dance", "edm": "Dance", "techno": "Dance", "electronic": "Dance",
             "afro": "Dance", "afrobeats": "Dance", "alternative": "Rock", "indie": "Rock", "metal": "Rock",
             "ballad": "Chill", "lofi": "Chill", "lo-fi": "Chill", "r&b": "Pop", "rnb": "Pop"}
    return alias.get(low, g)


def _lang_from_title(title: str) -> str:
    if _CYR.search(title):
        return "bg"
    if _GRK.search(title):
        return "el"
    if _TUR.search(title):
        return "tr"
    return ""


def _cache_path(fp: str):
    from .stems import stems_dir
    return stems_dir() / f"{fp}_genre.json"


def features(ta, vm=None, measure: bool = True) -> dict:
    """Measured numbers behind the genre (cached next to the stems). measure=False: cached only."""
    fp = ta.fingerprint
    if fp in _memo:
        return _memo[fp]
    f = _cache_path(fp)
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("v") == GENRE_VERSION:
            if measure and "emb" not in d:
                _hear(ta, d)
                f.write_text(json.dumps(d), encoding="utf-8")
            _memo[fp] = d
            return d
    except (OSError, ValueError):
        pass
    if not measure:
        return {}
    d = {"v": GENRE_VERSION}
    try:
        d.update(_measure(ta))
    except Exception:  # noqa: BLE001 - a song that cannot be read just has fewer clues
        pass
    _hear(ta, d)
    try:
        f.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass
    _memo[fp] = d
    return d


def _hear(ta, d: dict) -> None:
    """Add the genre network's embedding to a song's numbers (genrenet), when it can be had."""
    from . import audio, genrenet

    try:
        d["emb"] = genrenet.embed(audio.load(ta.path, sr=genrenet.SR).mean(0))
    except Exception:  # noqa: BLE001 - the measured rules still work without it
        pass


def _measure(ta) -> dict:
    import librosa
    import soundfile as sf

    from . import audio
    from .stems import vocals_path

    out: dict = {}
    sr2 = 22050
    vp = vocals_path(ta.path)
    if vp.exists():
        v, sr = sf.read(str(vp), dtype="float32", always_2d=True)
        v = librosa.resample(v.mean(1), orig_sr=sr, target_sr=sr2)
        hop = 512
        rms = librosa.feature.rms(y=v, hop_length=hop)[0]
        act = rms > max(1e-4, 0.25 * np.percentile(rms, 90))
        if act.sum() > 50:
            on = librosa.onset.onset_detect(y=v, sr=sr2, hop_length=hop, units="frames")
            on = on[on < len(act)]
            secs = act.sum() * hop / sr2
            out["vox_onsets"] = round(float(np.sum(act[on]) / max(1.0, secs)), 3)     # syllables per sung second
            S = np.abs(librosa.stft(v, n_fft=2048, hop_length=hop))
            n = min(S.shape[1], len(act))
            chroma = librosa.feature.chroma_stft(S=S[:, :n] ** 2, sr=sr2)
            ca = chroma[:, act[:n]]
            out["vox_peak"] = round(float(np.median(ca.max(0) / (ca.sum(0) + 1e-9))), 4)  # sustained pitch
            flat = librosa.feature.spectral_flatness(S=S[:, :n])[0][act[:n]]
            out["vox_flat"] = round(float(np.median(flat)), 5)
            out["vox_share"] = round(float(act.mean()), 3)
    x = audio.load(ta.path, sr=sr2).mean(0)
    cen = librosa.feature.spectral_centroid(y=x, sr=sr2, hop_length=2048)[0]
    out["centroid_khz"] = round(float(np.median(cen)) / 1000, 3)
    # Four on the floor: a strong beat-period pulse in the low band.
    oenv = librosa.onset.onset_strength(y=x, sr=sr2, hop_length=512, fmax=200)
    if len(ta.beats) > 8 and len(oenv) > 100:
        bt = np.asarray(ta.beats, float)
        fr = librosa.time_to_frames(bt, sr=sr2, hop_length=512)
        fr = fr[(fr > 0) & (fr < len(oenv))]
        mids = ((fr[:-1] + fr[1:]) // 2)
        on_b = float(np.mean(oenv[fr])) if len(fr) else 0.0
        off_b = float(np.mean(oenv[mids])) if len(mids) else 1.0
        out["kick_on_beat"] = round(on_b / (off_b + 1e-9), 3)
    return out


def language(ta, measure: bool = True) -> str:
    """bg, tr, el, en or '' (unknown), from the cached Whisper reading or the title."""
    d = features(ta, measure=measure)
    lang = d.get("lang") or ""
    if lang:
        return _LANGS.get(lang, lang)
    return _lang_from_title(ta.title) or ""


def style(ta, vm, measure: bool = True) -> str:
    """rap, dance, rock, chill or pop (see module doc)."""
    from .mood import drum_level, fold_bpm, soft, style as mix_style, sub_share

    d = features(ta, vm, measure)
    if soft(ta, vm):
        return "chill"
    ms = mix_style(ta, vm)
    act = float(np.mean(vm.bar_activity)) if vm is not None and len(vm.bar_activity) else 0.0
    ons = d.get("vox_onsets", 0.0)
    peak = d.get("vox_peak", 0.5)
    sub = sub_share(ta)
    fb = fold_bpm(ta.bpm)
    rap = act >= 0.45 and ons >= RAP_ONSETS and peak < RAP_PEAK
    if rap:
        return "rap"
    kick = d.get("kick_on_beat", 1.0)
    if (ms == "club" or (kick >= 1.6 and ta.beat_stability < 0.02)) and 115 <= fb <= 150:
        return "dance"
    dl = drum_level(ta)
    if ms == "loose" and (sub is None or sub < -9.0) and d.get("centroid_khz", 0) >= 2.0 and (dl is None or dl > -10):
        return "rock"
    return "pop"


def auto_genre(ta, vm, measure: bool = True) -> str:
    from .genrenet import label

    lang = language(ta, measure)
    heard = label(features(ta, vm, measure), lang)
    if heard:
        return heard
    st = style(ta, vm, measure)
    if lang == "bg":
        return "Bulgarian rap" if st == "rap" else "Pop folk"
    if lang == "tr":
        return "Turkish rap" if st == "rap" else "Turkish pop"
    if lang == "el":
        return "Greek"
    return {"rap": "Hip hop", "dance": "Dance", "rock": "Rock", "chill": "Chill"}.get(st, "Pop")


def guesses(paths) -> dict[str, str]:
    """The genre MyDJ hears in each song, from the network's cached numbers only: nothing is
    decoded or measured here. Songs that are not learned yet are left out."""
    from pathlib import Path

    from .analysis import fingerprint
    from .genrenet import label

    out = {}
    for p in paths:
        try:
            path = Path(p).resolve()
            fp = fingerprint(path)
            if fp in _heard:
                out[p] = _heard[fp]
                continue
            d = _memo.get(fp) or {}
            if not d.get("emb"):
                d = json.loads(_cache_path(fp).read_text(encoding="utf-8"))
            if d.get("v") != GENRE_VERSION:
                continue
            lang = _LANGS.get(d.get("lang") or "", d.get("lang") or "") or _lang_from_title(path.stem)
            g = label(d, lang)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if g:
            out[p] = _heard[fp] = g
    return out


def vibe(ta, vm, energy: float = 0.0) -> str:
    """sad, chill, groove or hype. energy: mood.track_energy for the song in its playlist (z-score)."""
    from .mood import fold_bpm, soft

    s = soft(ta, vm)
    fb = fold_bpm(ta.bpm)
    if s and ta.key_mode == "minor":
        return "sad"
    if s or energy < -0.7:
        return "chill" if ta.key_mode == "major" or fb >= 100 else "sad"
    if energy > 0.6 or (fb >= 124 and energy > 0.1):
        return "hype"
    return "groove"


def fill(tracks, ctx, genres=None) -> list[str]:
    """Genres for a set: the user's own where given, the automatic one (from cached clues only,
    so planning never waits on audio) everywhere else."""
    out = []
    for i, t in enumerate(tracks):
        g = (genres[i] if genres and i < len(genres) and genres[i] else "") or ""
        if not g.strip():
            try:
                vm = ctx[i].vm if ctx is not None and i < len(ctx) else None
                g = auto_genre(t, vm, measure=False)
            except Exception:  # noqa: BLE001 - no genre is better than no set
                g = ""
        out.append(g)
    return out


def describe(ta, vm) -> dict:
    return {"genre": auto_genre(ta, vm), "language": language(ta), "style": style(ta, vm)}
