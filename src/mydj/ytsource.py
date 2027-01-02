"""Songs from YouTube, through the YT7th download engine.

MyDJ is one more host of YT7th (like its DaVinci Resolve and Premiere plugins): it talks to the
YT7th engine daemon with YT7th's own stdlib-only client and never downloads anything itself.

  - YT7th is found at MYDJ_YT7TH_DIR, or next to this project (Documents/Projects/YT7th).
  - The engine is YT7th's main.py --serve, on MyDJ's own Python (or YT7th's, in a source checkout).
  - Downloads are only for personal, non-commercial use, and they need the non-commercial
    setting on (it is on by default). YouTube's terms and the songs' rights still apply:
    the user is responsible for what they download.
"""

from __future__ import annotations

import html
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ATTEMPTS = 3   # tries per song: YouTube's 403s are usually gone on the next one

NOTICE = ("Downloading from YouTube is for personal, non-commercial use only. YouTube's terms and "
          "the artists' rights still apply, and you are responsible for what you download.")


def settings_path() -> Path:
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "settings.json"


def load_settings() -> dict:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(s: dict) -> None:
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
    tmp.replace(p)


def noncommercial() -> bool:
    return bool(load_settings().get("noncommercial", True))


def yt7th_dir() -> Path:
    env = os.getenv("MYDJ_YT7TH_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[3] / "YT7th"


def _client_module():
    path = yt7th_dir() / "hosts" / "common" / "engine_client.py"
    if not path.is_file():
        raise RuntimeError(f"YT7th was not found at {yt7th_dir()}. Set MYDJ_YT7TH_DIR to its folder.")
    spec = importlib.util.spec_from_file_location("yt7th_engine_client", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ffmpeg_on_path() -> None:
    """The downloader looks for a program named ffmpeg. A Mac has none, so MyDJ's own copy, which
    has its version in the name, is linked under that name."""
    if shutil.which("ffmpeg"):
        return
    from .audio import _ffmpeg

    link = settings_path().parent / "bin" / "ffmpeg"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    link.symlink_to(_ffmpeg())
    os.environ["PATH"] = f"{link.parent}{os.pathsep}{os.environ.get('PATH', '')}"


START_S = 90.0          # a first start on a slow disk, with a virus scanner reading every file
DISK_GB = 0.5           # room a download needs: the song in two formats, the engine's files and Windows


def _launch_command(ec) -> list[str]:
    """How to start YT7th's engine, as a list: a command in one string broke at the first space in a
    path, and the engine then never came. YT7TH_ENGINE_CMD still overrides it."""
    if os.getenv("YT7TH_ENGINE_CMD"):
        return ec._launch_command()
    root = yt7th_dir()
    own = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")      # a source checkout
    return [str(own) if own.is_file() else sys.executable, str(root / "main.py"), "--serve"]


STOP_GB = 0.15          # a drive this full ends the downloads that are left: the PC needs the rest


def _need_room(library: Path, least: float = 0.0) -> None:
    """Say so when a drive is full: the engine cannot even start then, and only seemed slow.
    With least, a running batch only stops below that many GB."""
    seen = set()
    for folder in (library, settings_path().parent, Path(tempfile.gettempdir())):
        there = next((d for d in (folder, *folder.parents) if d.exists()), None)
        if there is None:
            continue
        there = there.resolve()
        if there.anchor in seen:
            continue
        seen.add(there.anchor)
        free = shutil.disk_usage(there).free / 2 ** 30
        if free < (least or DISK_GB):
            where = f"drive {there.drive}" if there.drive else "the disk"
            more = max(1, math.ceil((DISK_GB - free) * 1024))
            raise RuntimeError(f"Not enough space on {where} to download songs ({free * 1024:.0f} MB left). Free at least {more} MB, then try again.")


def _start_engine(ec):
    """A client for YT7th's engine: the one that runs, or a new one. It is started twice at most, and
    what it said goes to the engine log when it does not come up."""
    def running():
        state = ec._read_state()
        ok = state and ec._health(ec._base_url(state), timeout=3.0)
        return ec.EngineClient(ec._base_url(state), state["token"]) if ok else None

    client = running()
    if client is not None:
        return client
    argv = _launch_command(ec)
    if not argv:
        raise RuntimeError("The YouTube downloader is missing from this MyDJ. Install MyDJ again.")
    log = settings_path().parent / "logs" / "yt7th.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    begun = time.time()
    for turn in (1, 2):
        try:
            with log.open("wb") as out:
                p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=str(yt7th_dir()), **flags)
        except OSError as e:
            why = str(e)
        else:
            until = time.time() + START_S
            while time.time() < until and p.poll() is None:
                client = running()
                if client is not None:
                    print(f"YT7th engine: up in {time.time() - begun:.1f} s", file=sys.stderr, flush=True)
                    return client
                time.sleep(0.15)
            code = p.poll()
            why = f"it ended with code {code}" if code is not None else f"no answer in {START_S:.0f} s"
            if code is None:
                p.kill()
                p.wait()
            why += ": " + log.read_text(encoding="utf-8", errors="replace")[-1500:].strip()
        print(f"YT7th engine: start {turn} failed, {why}\n  command: {argv}", file=sys.stderr, flush=True)
    raise RuntimeError("The YouTube downloader did not start. Try again; if it keeps failing, use Report a problem in Settings.")


def warm() -> None:
    """Start the download engine before the first song needs it. Quiet: a fetch reports the trouble."""
    if not noncommercial():
        return
    try:
        _need_room(default_library())
        _connect()
    except Exception as e:  # noqa: BLE001
        print(f"YT7th engine: not started ahead of time, {e}", file=sys.stderr, flush=True)


def default_library() -> Path:
    return Path(load_settings().get("library", Path.home() / "Music" / "MyDJ"))


# Links from music services that do not let anyone download: their page names the song, and
# the song is then found on YouTube. Everything else that is a link goes to the downloader as is
# (it reads YouTube, YouTube Music, SoundCloud and hundreds of other sites).
_NAME_ONLY = ("open.spotify.com", "spotify.link", "music.apple.com", "itunes.apple.com", "deezer.com",
              "deezer.page.link", "tidal.com", "listen.tidal.com", "shazam.com", "music.amazon.", "soundhound.com")
_BULLET = re.compile(r"^\s*(?:\d{1,3}[.)]\s+|[-*\u2022]\s+)")
_client = None


def parse_queries(text: str | list[str]) -> list[str]:
    """One song per line. Bullets and list numbers are dropped, empty lines and repeats skipped.
    Several links pasted on one line count as several songs."""
    lines = text.splitlines() if isinstance(text, str) else [l for t in text for l in str(t).splitlines()]
    out: list[str] = []
    for line in lines:
        line = _BULLET.sub("", line).strip().strip('"').strip()
        if not line:
            continue
        links = re.findall(r"https?://\S+", line)
        for q in (links if len(links) > 1 else [line]):
            if q not in out:
                out.append(q)
    return out


def _page_title(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=10) as r:
        page = r.read(400_000).decode("utf-8", "replace")
    m = (re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', page)
         or re.search(r"<title[^>]*>(.*?)</title>", page, re.S))
    title = html.unescape(m.group(1)).strip() if m else ""
    desc = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]+)"', page)
    return f"{title} || {html.unescape(desc.group(1))}" if desc else title


def name_from_link(url: str) -> str | None:
    """'Artist - Song' read from a streaming service's page, or None."""
    try:
        raw = _page_title(url)
    except (OSError, ValueError):
        return None
    title, _, desc = raw.partition(" || ")
    title = re.sub(r"\s*[|\-]\s*(Spotify|Apple Music|Deezer|TIDAL|Shazam|Amazon Music)\s*$", "", title, flags=re.I)
    # Spotify: "Song - song and lyrics by Artist"; description "Artist · Album · Song · 2024".
    m = re.match(r"(.+?) - song(?: and lyrics)? by (.+)", title, re.I)
    if m:
        return f"{m.group(2)} - {m.group(1)}"
    m = re.match(r"(.+?) by (.+?)(?: on .+)?$", title, re.I)   # Apple Music, Deezer: "Song by Artist"
    if m:
        return f"{m.group(2)} - {m.group(1)}"
    if desc and "\u00b7" in desc:                                 # "Artist · Album · ..." (Spotify)
        return f"{desc.split('\u00b7')[0].strip()} - {title}"
    return title or None


def _target(q: str) -> tuple[str, str]:
    """What to ask the downloader for, and how to name it to the user."""
    if not re.match(r"https?://", q, re.I):
        return f"ytsearch1:{q}", q
    host = urllib.parse.urlparse(q).netloc.lower()
    if any(h in host for h in _NAME_ONLY):
        name = name_from_link(q)
        if not name:
            raise RuntimeError("could not read the song's name from that link")
        return f"ytsearch1:{name}", name
    return q, q


class _Silent:
    """yt-dlp's messages go nowhere: they can name a cookie file, and the engine log is shared."""

    def debug(self, *a):
        pass

    info = warning = error = debug


def _extract(opts: dict, target: str, signin: bool) -> dict:
    """yt-dlp's answer without downloading. Without the sign-in first; only YouTube's bot check
    brings it in, and only if the user turned it on."""
    import yt_dlp
    from . import ytsignin

    def run(extra: dict) -> dict:
        with yt_dlp.YoutubeDL({**opts, "logger": _Silent(), **extra}) as ydl:
            info = ydl.extract_info(target, download=False) or {}
            if "entries" in info:
                info["entries"] = list(info["entries"] or [])
            return info

    try:
        return run({})
    except Exception as e:  # noqa: BLE001
        if ytsignin.trouble(e) != "blocked":
            raise
    extra = ytsignin.ydl_opts() if signin else {}
    if not extra:
        raise RuntimeError(ytsignin.BLOCKED)
    try:
        return run(extra)
    except Exception as e:  # noqa: BLE001
        what = ytsignin.trouble(e)
    raise RuntimeError(ytsignin.BLOCKED_SIGNED if what == "blocked" else ytsignin.UNREADABLE if what
                       else "YouTube did not answer. Check the connection and try again.") from None


def _ours(e: Exception) -> bool:
    """Whether an error is one of the messages above, to be shown as it is."""
    from . import ytsignin

    return str(e) in (ytsignin.BLOCKED, ytsignin.BLOCKED_SIGNED, ytsignin.UNREADABLE)


def search(query: str, n: int = 6, signin: bool = True, full: bool = False) -> list[dict]:
    """The top YouTube results for a name, to pick the right one from. Metadata only, nothing is
    downloaded: id, title, channel, length, link and a thumbnail. full adds what ytfind ranks by."""
    q = " ".join(str(query).split())[:200]
    if not q:
        return []
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True,
            "socket_timeout": 15, "noplaylist": True}
    try:
        info = _extract(opts, f"ytsearch{max(1, min(int(n), 20))}:{q}", signin)
    except Exception as e:  # noqa: BLE001
        if _ours(e):
            raise
        raise RuntimeError("YouTube did not answer. Check the connection and try again.") from None
    out, seen = [], set()
    for e in info.get("entries") or []:
        if not e or not e.get("id") or e["id"] in seen:      # YouTube can answer with one video twice
            continue
        seen.add(e["id"])
        thumbs = e.get("thumbnails") or []
        out.append({"id": e["id"], "title": e.get("title") or "", "channel": e.get("channel") or e.get("uploader") or "",
                    "duration": e.get("duration"), "url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                    "thumb": (thumbs[-1].get("url") if thumbs else None)})
        if full:
            out[-1] |= {"views": e.get("view_count") or 0, "verified": bool(e.get("channel_is_verified")),
                        "live": e.get("live_status") in ("is_live", "is_upcoming", "post_live") or bool(e.get("is_live"))}
    return out


LIST_MAX = 1000          # songs read from one playlist
MIX_MAX = 100            # an endless radio mix stops here
_YT_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be")
_VIDEO_ID = re.compile(r"[\w-]{11}")
_NOISE = re.compile(r"\s*[\[(](?:the\s+)?(?:official|lyrics?|audio|visuali[sz]er|m/?v|hd|hq|4k|video)"
                    r"(?:[\s/&-]+(?:official|music|lyrics?|video|audio|visuali[sz]er|m/?v|clip|hd|hq|4k))*[\])]", re.I)


def list_link(url: str) -> tuple[str, int] | None:
    """The address to read a YouTube playlist, album or channel from, and how many songs to read at
    most. None for anything else. The address is built here: only ids are taken from the link."""
    try:
        u = urllib.parse.urlsplit(str(url).strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or host not in _YT_HOSTS:
        return None
    q = urllib.parse.parse_qs(u.query)
    lid, vid = (q.get("list") or [""])[0], (q.get("v") or [""])[0]
    if host == "youtu.be":
        vid = u.path.strip("/")
    site = "https://music.youtube.com" if host == "music.youtube.com" else "https://www.youtube.com"
    if re.fullmatch(r"[\w-]{2,100}", lid):
        if lid.startswith("RD") and not lid.startswith("RDCLAK"):      # a radio mix grows from one song
            return (f"https://www.youtube.com/watch?v={vid}&list={lid}", MIX_MAX) if _VIDEO_ID.fullmatch(vid) else None
        return f"{site}/playlist?list={lid}", LIST_MAX
    m = re.match(r"/browse/([\w-]{4,100})/?$", u.path)
    if m and host == "music.youtube.com":
        return f"{site}/browse/{m.group(1)}", LIST_MAX
    m = re.match(r"/(@[\w.%-]{1,100}|channel/[\w-]{4,60}|c/[\w.%-]{1,100}|user/[\w.%-]{1,100})(?:/|$)", u.path)
    if m:
        return f"https://www.youtube.com/{m.group(1)}/videos", LIST_MAX
    return None


def song_name(title: str, artist: str) -> str:
    """'Artist - Song' for a file name: YouTube Music titles leave the artist out."""
    title = _NOISE.sub("", title).strip(" -|") or title.strip()
    if not artist or " - " in title or "\u2013" in title or artist.lower() in title.lower():
        return title
    return f"{artist} - {title}"


def soundcloud(query: str, n: int = 4) -> list[dict]:
    """SoundCloud's matches for a song YouTube would not give, for the user to choose from.
    Nothing is downloaded and no sign-in is used."""
    q = " ".join(str(query).split())[:200]
    if not q:
        return []
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "socket_timeout": 15}
    try:
        info = _extract(opts, f"scsearch10:{q}", False)
    except Exception:  # noqa: BLE001
        raise RuntimeError("SoundCloud did not answer. Check the connection and try again.") from None
    out, seen = [], set()
    for e in info.get("entries") or []:
        url = str((e or {}).get("webpage_url") or (e or {}).get("url") or "")
        secs = (e or {}).get("duration")
        if not url.startswith("https://soundcloud.com/") or (secs and secs <= 31) or url in seen:    # 30 second previews
            continue
        seen.add(url)
        out.append({"url": url, "title": e.get("title") or url.rsplit("/", 1)[-1], "channel": e.get("uploader") or "",
                    "duration": secs})
    return out[:max(1, min(int(n), 8))]


def _video_name(url: str) -> str:
    """A linked video's name, from YouTube's public embed lookup, or ''."""
    try:
        q = urllib.parse.urlencode({"url": url, "format": "json"})
        with urllib.request.urlopen(f"https://www.youtube.com/oembed?{q}", timeout=8) as r:
            d = json.loads(r.read(100_000))
        return song_name(str(d.get("title") or "")[:300], re.sub(r"\s+-\s+Topic$", "", str(d.get("author_name") or "")))
    except (OSError, ValueError, AttributeError):
        return ""


def _youtube(target: str) -> bool:
    """Whether the downloader will be talking to YouTube: the only place the sign-in is for."""
    if target.startswith("ytsearch"):
        return True
    try:
        u = urllib.parse.urlsplit(target)
        return u.scheme in ("http", "https") and (u.hostname or "").lower() in _YT_HOSTS
    except ValueError:
        return False


def playlist(url: str, signin: bool = True) -> dict:
    """What is in a YouTube or YouTube Music playlist, album or channel, to pick songs from.
    Names and lengths only, nothing is downloaded."""
    found = list_link(url)
    if found is None:
        raise RuntimeError("That is not a YouTube playlist, album or channel link.")
    target, most = found
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
            "socket_timeout": 20, "playlistend": most}
    try:
        info = _extract(opts, target, signin)
        entries = info.get("entries") or []
    except Exception as e:  # noqa: BLE001
        if _ours(e):
            raise
        low = str(e).lower()
        if any(w in low for w in ("private", "does not exist", "unviewable", "sign in", "not found", "404")):
            raise RuntimeError("YouTube does not show this playlist. If it is yours, set it to Unlisted or Public "
                               "and try again.") from None
        raise RuntimeError("YouTube did not answer. Check the connection and try again.") from None
    songs, seen, hidden = [], set(), 0
    for e in entries:
        vid, title = str((e or {}).get("id") or ""), str((e or {}).get("title") or "").strip()
        if not _VIDEO_ID.fullmatch(vid) or title.lower() in ("", "[private video]", "[deleted video]"):
            hidden += 1
            continue
        if vid in seen:
            continue
        seen.add(vid)
        artist = re.sub(r"\s+-\s+Topic$", "", str(e.get("channel") or e.get("uploader") or "")).strip()
        songs.append({"id": vid, "title": title, "channel": artist, "name": song_name(title, artist),
                      "duration": e.get("duration"), "url": f"https://www.youtube.com/watch?v={vid}",
                      "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"})
    title = re.sub(r"^Album - ", "", str(info.get("title") or "Playlist"))
    return {"title": title, "by": info.get("channel") or info.get("uploader") or "", "songs": songs, "hidden": hidden,
            "more": len(entries) >= most}


def safe_name(name: str, most: int = 140) -> str:
    """A name every file system takes, never a path."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', " ", str(name))
    name = " ".join(name.split())[:most].strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name or "Song"


def _shelve(src: Path, library: Path, name: str, tags: dict | None) -> Path:
    """Move a finished download into the library in one step, so a scan never sees half a file.
    The same song again takes the place it has; another song of the same name gets its own."""
    part = library / f".{os.getpid()}-{time.time_ns()}.part"
    try:
        made = False
        if tags:
            from .audio import _ffmpeg

            cmd = [_ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-i", str(src), "-map", "0", "-c", "copy",
                   "-id3v2_version", "3", *(x for k, v in tags.items() if v for x in ("-metadata", f"{k}={v}")),
                   "-f", "mp3", str(part)]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                made = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=flags).returncode == 0
            except (OSError, subprocess.SubprocessError):
                made = False
        if not made:
            shutil.copyfile(src, part)
        size, stem = part.stat().st_size, safe_name(name)
        for k in range(1, 100):
            out = library / f"{stem}{f' ({k})' if k > 1 else ''}{src.suffix.lower()}"
            if not out.exists():
                part.replace(out)
                return out
            if abs(out.stat().st_size - size) <= 0.02 * size:
                return out
        raise RuntimeError("too many songs with that name in the folder")
    finally:
        part.unlink(missing_ok=True)


_stop: dict[str, set[int] | None] = {}      # batch -> songs to cancel, None for all of them


def cancel(batch: str, i: int | None = None) -> None:
    """Stop a running batch, or one song of it. Songs already there stay."""
    if batch not in _stop:
        return
    if i is None:
        _stop[batch] = None
    elif _stop[batch] is not None:
        _stop[batch].add(int(i))


_starting = threading.Lock()


def _connect():
    """One YT7th client for the whole session: starting the engine is the slow part."""
    global _client
    with _starting:                  # the warm start and a download may come at once
        ec = _client_module()
        if _client is not None:
            try:
                _client.list_jobs()
                return ec, _client
            except Exception:  # noqa: BLE001 - the engine went away: start it again
                _client = None
        if os.name != "nt":
            _ffmpeg_on_path()
        _client = _start_engine(ec)
        return ec, _client


def fetch(queries, library: Path | None = None, on_status=print, on_item=None, timeout: float = 900.0,
          songs=None, batch: str = "", signin: bool = True, strict: bool = False) -> list[Path]:
    """Download songs as MP3 into the library: links from almost any site, song names searched on
    YouTube, or songs picked from a list ({id, title, channel}). They run one after another;
    on_item reports each one as it moves (status, percent, title) and the moment its file is there,
    so it can join the library and the set right away. Returns every file that arrived.
    signin off keeps the user's YouTube sign-in out of it, whatever is set. strict is for songs an
    addon asked for: every video is looked up first, and live streams, long videos and big files
    are refused (ytfind)."""
    if not noncommercial():
        raise RuntimeError("YouTube downloads need the non-commercial setting on.")
    library = Path(library or default_library())
    library.mkdir(parents=True, exist_ok=True)
    items = [{"i": 0, "query": q, "status": "starting", "percent": 0.0, "title": "", "files": [], "error": ""}
             for q in parse_queries(queries or [])]
    for x in (songs or [])[:LIST_MAX]:
        vid = str(x.get("id") or "")
        if not _VIDEO_ID.fullmatch(vid):
            continue
        title, artist = str(x.get("title") or "")[:300], str(x.get("channel") or "")[:200]
        items.append({"i": 0, "query": f"https://www.youtube.com/watch?v={vid}", "status": "starting", "percent": 0.0,
                      "title": song_name(title, artist), "files": [], "error": "",
                      "song": {"id": vid, "title": title, "channel": artist}})
    for i, it in enumerate(items):
        it["i"] = i
    report = on_item or (lambda it: None)
    for it in items:
        report(dict(it))
    if not items:
        return []
    _sweep(library)
    batch = batch or f"b{time.time_ns()}"
    _stop[batch] = set()
    # Each song lands in a folder of its own first: YouTube titles repeat ("Intro"), and the
    # library must never see a file that is still being written.
    work = settings_path().parent / "downloads" / f"{os.getpid()}-{time.time_ns()}"
    files: list[Path] = []
    try:
        _need_room(library)          # after the songs are listed, so each one shows the reason
        on_status(NOTICE)
        _, client = _connect()
        _run_batch(items, client, library, work, batch, report, timeout, files, signin, strict)
    except Exception as e:
        _fail(items, str(e), report)
        raise
    finally:
        _stop.pop(batch, None)
        shutil.rmtree(work, ignore_errors=True)
    done = sum(1 for it in items if it["status"] == "done")
    on_status(f"{done} of {len(items)} downloaded")
    return files


OVER = ("done", "error", "cancelled")


def _fail(items, why: str, report) -> None:
    """Every song that is not over ends here, with the reason on its line: none is left "starting"."""
    for it in items:
        if it["status"] not in OVER:
            it["status"], it["error"] = "error", why
            report(dict(it))


def _disk_full(e) -> bool:
    """A full disk, as an error of ours or in the words of yt-dlp or ffmpeg."""
    if isinstance(e, OSError) and (e.errno == 28 or getattr(e, "winerror", None) in (39, 112)):
        return True
    return any(w in str(e).lower() for w in ("no space left", "errno 28", "not enough space on the disk", "winerror 112"))


def _sweep(library: Path) -> None:
    """Remove what a MyDJ that was closed or crashed in the middle of a download left behind. Only its own
    names, and only after a day: another window may still be at work."""
    old = time.time() - 24 * 3600
    try:
        left = [d for d in (settings_path().parent / "downloads").glob("*-*") if re.fullmatch(r"\d+-\d+", d.name)]
        left += [f for f in library.glob(".*.part") if re.fullmatch(r"\.\d+-\d+\.part", f.name)]
        for p in left:
            if p.stat().st_mtime < old:
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    except OSError:
        pass


def _run_batch(items, client, library: Path, work: Path, batch: str, report, timeout: float, files: list[Path],
               signin: bool = True, strict: bool = False) -> None:
    from . import ytsignin

    jobs: dict[int, str] = {}
    begun: dict[int, float] = {}       # when a song left the queue: waiting behind others is no failure
    tries = {it["i"]: 1 for it in items}

    signed: dict[int, bool] = {}       # whether the sign-in went with a song

    def submit(it):
        client_dir = work / str(it["i"])
        auth = ytsignin.engine_settings() if signin and _youtube(it["url"]) else {"cookies_browser": "none", "cookies_file": ""}
        signed[it["i"]] = auth["cookies_browser"] != "none" or bool(auth["cookies_file"])
        jobs[it["i"]] = client.submit(it["url"], {"audio_only": True, "format": "MP3", "download_dir": str(client_dir),
                                                  "subtitles": False, "known": bool(it.get("song") and it["title"]), **auth})["id"]
        begun.pop(it["i"], None)

    def stopped(it) -> bool:
        st = _stop.get(batch, set())
        return st is None or it["i"] in st

    def drop(it):
        if it["i"] in jobs:
            try:
                client.cancel(jobs[it["i"]])
            except Exception:  # noqa: BLE001 - it is over for us either way
                pass

    for it in items:
        if stopped(it):
            it["status"] = "cancelled"
        else:
            try:
                if strict:
                    from .ytfind import video

                    if "song" not in it:
                        raise RuntimeError("only a chosen video can be downloaded this way")
                    v = video(it["song"]["id"])
                    it["song"] = {k: v[k] for k in ("id", "title", "channel")}
                    it["title"] = song_name(v["title"], v["channel"])
                it["url"], name = _target(it["query"])
                if "song" not in it:
                    it["title"] = name if name != it["query"] else ""
                submit(it)
                it["status"] = "queued"
            except Exception as e:  # noqa: BLE001 - one bad line must not stop the rest
                it["status"], it["error"] = "error", str(e)
        report(dict(it))
    def no_room() -> None:
        """The disk is full: the songs that are left would all fail the same way, so they end now."""
        try:
            _need_room(library, STOP_GB)
            full = f"The disk filled up. Free some space on {library.drive or 'it'}, then try again."
        except RuntimeError as e:
            full = str(e)
        for it in items:
            if it["status"] not in OVER:
                drop(it)
        _fail(items, full, report)

    lost, looked = 0, time.monotonic()
    while any(it["status"] not in OVER for it in items):
        time.sleep(0.7)
        try:
            now = {j.get("id"): j for j in client.list_jobs()}
            lost = 0
        except Exception as e:  # noqa: BLE001 - one missed answer is no reason to give up
            lost += 1
            if lost < 10:
                continue
            for it in items:
                if it["status"] not in OVER:
                    it["status"], it["error"] = "error", f"lost the download engine ({e})"
                    report(dict(it))
            return
        if time.monotonic() - looked > 4:
            looked = time.monotonic()
            try:
                _need_room(library, STOP_GB)
            except RuntimeError:
                no_room()
                return
        for it in items:
            if it["status"] in OVER:
                continue
            job = now.get(jobs.get(it["i"]))
            if stopped(it) and (job or {}).get("status") != "done":     # one just finished is kept
                drop(it)
                it["status"], it["error"] = "cancelled", ""
                report(dict(it))
                continue
            if job is None:
                it["status"], it["error"] = "error", "the download engine lost this song"
                report(dict(it))
                continue
            before = (it["status"], round(it["percent"]), it["title"])
            it["percent"] = float(job.get("percent") or 0)
            if "song" not in it:
                it["title"] = job.get("title") or it["title"]
            st = job.get("status") or "queued"
            if st == "done":
                got = [Path(f) for f in (job.get("files") or ([job["filepath"]] if job.get("filepath") else []))]
                got = [f for f in got if f.is_file()]
                if strict:
                    from .ytfind import MOST_BYTES

                    got = [f for f in got if f.stat().st_size <= MOST_BYTES]
                try:
                    song = it.get("song")
                    kept = [_shelve(f, library, it["title"] if song else f.stem,
                                    {"title": song["title"], "artist": song["channel"]} if song else None) for f in got]
                except (OSError, RuntimeError) as e:
                    if _disk_full(e):
                        no_room()
                        return
                    it["status"], it["error"] = "error", f"could not save it in the folder ({e})"
                else:
                    if kept:
                        it["status"], it["percent"], it["files"] = "done", 100.0, [str(f) for f in kept]
                        files += kept
                    else:
                        it["status"], it["error"] = "error", ("nothing on YouTube matches that name" if it["url"].startswith("ytsearch")
                                                             else "that link had no song to download")
                shutil.rmtree(work / str(it["i"]), ignore_errors=True)
            elif st in ("error", "cancelled") or time.time() - begun.get(it["i"], time.time()) > timeout:
                err = job.get("error") or ("timed out" if st not in ("error", "cancelled") else st)
                if st == "error" and _disk_full(err):
                    no_room()
                    return
                drop(it)
                what = ytsignin.trouble(err) if st == "error" and _youtube(it["url"]) else None
                if what:
                    # Asking again at once changes nothing, and with a sign-in it risks the account.
                    it["status"], it["blocked"] = "error", True
                    it["error"] = (ytsignin.UNREADABLE if what == "unreadable"
                                   else ytsignin.BLOCKED_SIGNED if signed.get(it["i"]) else ytsignin.BLOCKED)
                    # The song's name, for looking it up somewhere else.
                    it["title"] = it["title"] or (it["url"].partition(":")[2] if it["url"].startswith("ytsearch")
                                                  else _video_name(it["url"]))
                    report(dict(it))
                    continue
                # YouTube now and then refuses a download (HTTP 403) that works a moment later.
                if st != "cancelled" and tries[it["i"]] < ATTEMPTS:
                    tries[it["i"]] += 1
                    it["status"], it["error"] = "retrying", f"try {tries[it['i']]} of {ATTEMPTS}: {err}"
                    try:
                        submit(it)
                    except Exception as e:  # noqa: BLE001
                        it["status"], it["error"] = "error", str(e)
                    report(dict(it))
                    continue
                it["status"], it["error"] = ("cancelled" if st == "cancelled" else "error"), str(err)
                if strict and it["status"] == "error":
                    from .ytfind import why

                    it["error"] = why(err)
            elif st in ("downloading", "running", "processing", "converting") or it["percent"] > 0:
                begun.setdefault(it["i"], time.time())
                it["status"] = "downloading"
            elif it["status"] != "retrying":
                it["status"] = "queued"
            if (it["status"], round(it["percent"]), it["title"]) != before or it["status"] in OVER:
                report(dict(it))
