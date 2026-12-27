"""Songs from YouTube, through the YT7th download engine.

MyDJ is one more host of YT7th (like its DaVinci Resolve and Premiere plugins): it talks to the
YT7th engine daemon with YT7th's own stdlib-only client and never downloads anything itself.

  - YT7th is found at MYDJ_YT7TH_DIR, or next to this project (Documents/Projects/YT7th).
  - The engine is started with YT7th's own launcher; in a source checkout MyDJ points it at
    YT7th's venv and main.py --serve.
  - Downloads are only for personal, non-commercial use, and they need the non-commercial
    setting on (it is on by default). YouTube's terms and the songs' rights still apply:
    the user is responsible for what they download.
"""

from __future__ import annotations

import html
import importlib.util
import json
import os
import re
import shutil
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


def _ensure_launcher() -> None:
    """In a source checkout there is no bundled engine binary: run YT7th's main.py --serve."""
    if os.name != "nt":
        _ffmpeg_on_path()
    if os.getenv("YT7TH_ENGINE_CMD"):
        return
    root = yt7th_dir()
    py, main = root / ".venv" / "Scripts" / "python.exe", root / "main.py"
    if py.is_file() and main.is_file():
        if " " in str(py) or " " in str(main):
            raise RuntimeError("The YT7th path has a space in it; set YT7TH_ENGINE_CMD to start its engine.")
        os.environ["YT7TH_ENGINE_CMD"] = f"{py} {main} --serve"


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


def search(query: str, n: int = 6) -> list[dict]:
    """The top YouTube results for a name, to pick the right one from. Metadata only, nothing is
    downloaded: id, title, channel, length, link and a thumbnail."""
    import yt_dlp

    q = " ".join(str(query).split())[:200]
    if not q:
        return []
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True,
            "socket_timeout": 15, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{max(1, min(int(n), 10))}:{q}", download=False) or {}
    out = []
    for e in info.get("entries") or []:
        if not e or not e.get("id"):
            continue
        thumbs = e.get("thumbnails") or []
        out.append({"id": e["id"], "title": e.get("title") or "", "channel": e.get("channel") or e.get("uploader") or "",
                    "duration": e.get("duration"), "url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                    "thumb": (thumbs[-1].get("url") if thumbs else None)})
    return out


def _connect():
    """One YT7th client for the whole session: starting the engine is the slow part."""
    global _client
    ec = _client_module()
    if _client is not None:
        try:
            _client.list_jobs()
            return ec, _client
        except Exception:  # noqa: BLE001 - the engine went away: start it again
            _client = None
    _ensure_launcher()
    _client = ec.connect(timeout=45.0)
    return ec, _client


def fetch(queries, library: Path | None = None, on_status=print, on_item=None, timeout: float = 900.0) -> list[Path]:
    """Download songs as MP3 into the library: links from almost any site, or song names searched
    on YouTube. All of them start at once; on_item reports each one as it moves (status, percent,
    title) and the moment its file is there, so it can join the library and the set right away.
    Returns every file that arrived."""
    if not noncommercial():
        raise RuntimeError("YouTube downloads need the non-commercial setting on.")
    library = Path(library or default_library())
    library.mkdir(parents=True, exist_ok=True)
    items = [{"i": i, "query": q, "status": "starting", "percent": 0.0, "title": "", "files": [], "error": ""}
             for i, q in enumerate(parse_queries(queries))]
    report = on_item or (lambda it: None)
    for it in items:
        report(dict(it))
    if not items:
        return []
    on_status(NOTICE)
    ec, client = _connect()
    settings = {"audio_only": True, "format": "MP3", "download_dir": str(library), "subtitles": False}
    jobs: dict[int, dict] = {}

    def submit(it):
        try:
            url, name = _target(it["query"])
            it["title"] = name if name != it["query"] else ""
            it["url"] = url
            jobs[it["i"]] = client.submit(url, settings)
            it["status"], it["started"] = "queued", time.time()
        except Exception as e:  # noqa: BLE001 - one bad line must not stop the rest
            it["status"], it["error"] = "error", str(e)
        report(dict(it))

    for it in items:
        submit(it)
    files: list[Path] = []
    attempts = {it["i"]: 1 for it in items}
    while any(it["status"] not in ("done", "error", "cancelled") for it in items):
        time.sleep(0.7)
        for it in items:
            if it["status"] in ("done", "error", "cancelled") or it["i"] not in jobs:
                continue
            try:
                job = client.get_job(jobs[it["i"]]["id"])
            except Exception as e:  # noqa: BLE001
                it["status"], it["error"] = "error", f"lost the download engine ({e})"
                report(dict(it))
                continue
            before = (it["status"], round(it["percent"]), it["title"])
            it["percent"] = float(job.get("percent") or 0)
            it["title"] = job.get("title") or it["title"]
            st = job.get("status") or "queued"
            if st == "done":
                got = [Path(f) for f in (job.get("files") or ([job["filepath"]] if job.get("filepath") else []))]
                got = [f for f in got if f.is_file()]
                if got:
                    it["status"], it["percent"], it["files"] = "done", 100.0, [str(f) for f in got]
                    files += got
                else:
                    it["status"], it["error"] = "error", ("nothing on YouTube matches that name" if it.get("url", "").startswith("ytsearch")
                                                         else "that link had no song to download")
            elif st in ("error", "cancelled") or time.time() - it.get("started", time.time()) > timeout:
                err = job.get("error") or ("timed out" if st not in ("error", "cancelled") else st)
                # YouTube now and then refuses a download (HTTP 403) that works a moment later.
                if st != "cancelled" and attempts[it["i"]] < ATTEMPTS:
                    attempts[it["i"]] += 1
                    it["status"], it["error"] = "retrying", f"try {attempts[it['i']]} of {ATTEMPTS}: {err}"
                    report(dict(it))
                    time.sleep(1.5)
                    jobs[it["i"]] = client.submit(it["url"], settings)
                    it["started"] = time.time()
                    continue
                it["status"], it["error"] = ("cancelled" if st == "cancelled" else "error"), str(err)
            else:
                it["status"] = "downloading" if st in ("downloading", "running", "processing", "converting") or it["percent"] > 0 else "queued"
            if (it["status"], round(it["percent"]), it["title"]) != before or it["status"] in ("done", "error", "cancelled"):
                report(dict(it))
    done = sum(1 for it in items if it["status"] == "done")
    on_status(f"{done} of {len(items)} downloaded")
    return files
