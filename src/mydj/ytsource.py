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

import importlib.util
import json
import os
import time
from pathlib import Path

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


def _ensure_launcher() -> None:
    """In a source checkout there is no bundled engine binary: run YT7th's main.py --serve."""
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


def fetch(queries: list[str], library: Path | None = None, on_status=print, timeout: float = 900.0) -> list[Path]:
    """Download each query (a link, or a song name searched on YouTube) as MP3 into the
    library. Returns the files that arrived."""
    if not noncommercial():
        raise RuntimeError("YouTube downloads need the non-commercial setting on.")
    library = Path(library or default_library())
    library.mkdir(parents=True, exist_ok=True)
    ec = _client_module()
    _ensure_launcher()
    client = ec.connect()
    settings = {"audio_only": True, "format": "MP3", "download_dir": str(library), "subtitles": False}
    on_status(NOTICE)
    files: list[Path] = []
    for q in queries:
        q = q.strip()
        if not q:
            continue
        url = q if q.lower().startswith(("http://", "https://")) else f"ytsearch1:{q}"
        job = client.submit(url, settings)
        t0 = time.time()
        while job.get("status") not in ec.TERMINAL:
            if time.time() - t0 > timeout:
                client.cancel(job["id"])
                raise RuntimeError(f"Timed out downloading {q!r}")
            time.sleep(1.0)
            job = client.get_job(job["id"])
        if job["status"] != "done":
            on_status(f"  {q}: {job['status']}: {job.get('error') or ''}".rstrip(": "))
            continue
        got = [Path(f) for f in (job.get("files") or ([job["filepath"]] if job.get("filepath") else []))]
        files += [f for f in got if f.is_file()]
        on_status(f"  {q}: {', '.join(f.name for f in got) or 'no file'}")
    return files
