"""Step 1 of learning from real DJ mixes: find 2026 mixes on YouTube for every genre.

Searches SoundCloud (or YouTube) with yt-dlp (metadata only, nothing is downloaded here), keeps videos between
20 minutes and 3 hours, then reads each one's full metadata for chapters: a timestamped
tracklist gives the real track boundaries, which the miner uses instead of guessing.

    .venv/Scripts/python.exe tools/mixlearn/catalog.py [--per-query 12]

Writes %LOCALAPPDATA%/MyDJ/mixlearn/candidates_<source>.jsonl (one line per video).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, progress  # noqa: E402

# Genre -> search queries. The genre names map onto MyDJ's own families in genre.py.
QUERIES = {
    "house": ["house dj set 2026", "tech house mix 2026 dj set", "boiler room house 2026"],
    "afro_house": ["afro house dj set 2026", "afro house live set 2026"],
    "techno": ["techno dj set 2026", "melodic techno live set 2026"],
    "edm": ["edm festival mix 2026", "big room edm mix 2026 dj"],
    "dnb": ["drum and bass dj set 2026", "drum and bass mix 2026"],
    "hip_hop": ["hip hop dj mix 2026", "rap party mix 2026 dj", "hip hop club mix 2026"],
    "rnb": ["rnb dj mix 2026", "r&b party mix 2026"],
    "pop": ["pop party mix 2026 dj", "top 40 dj mix 2026", "pop remix dj set 2026"],
    "latin": ["reggaeton mix 2026 dj", "latin party mix 2026 dj"],
    "turkish": ["türkçe pop mix 2026 dj", "türkçe remix mix 2026", "turkish party mix 2026 dj"],
    "greek": ["greek party mix 2026 dj", "greek mix 2026 dj set"],
    "turkish_rap": ["türkçe rap mix 2026", "turkish rap mix 2026 dj"],
    "amapiano": ["amapiano mix 2026 dj"],
    "chill": ["chill house dj set 2026", "deep house dj set 2026"],
    "dance": ["dance party mix 2026 dj", "club mix 2026 dj set"],
}
MIN_S, MAX_S = 20 * 60, 3 * 3600


SOURCE = "sc"                      # "sc" SoundCloud (YouTube now needs a signed-in session to download)


def search(query: str, n: int) -> list[dict]:
    out = subprocess.run(["yt-dlp", f"{SOURCE}search{n}:{query}", "--flat-playlist", "-J", "--no-warnings"],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    if out.returncode:
        return []
    return [e for e in json.loads(out.stdout).get("entries", []) if e]


STAMP = re.compile(r"^\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s*[-.:|]?\s*(.+)$")


def stamps(desc: str) -> list[dict]:
    """A timestamped tracklist in the description ("00:00 Artist - Track"), as chapters."""
    out = []
    for ln in desc.splitlines():
        m = STAMP.match(ln)
        if m:
            parts = [int(x) for x in m.group(1).split(":")]
            t = parts[-1] + 60 * parts[-2] + (3600 * parts[0] if len(parts) == 3 else 0)
            out.append({"start": float(t), "title": m.group(2).strip()[:80]})
    ts = [c["start"] for c in out]
    return out if len(out) >= 4 and ts == sorted(ts) else []


def details(vid: str, url: str) -> dict | None:
    out = subprocess.run(["yt-dlp", "-J", "--skip-download", "--no-warnings", url],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    if out.returncode:
        return None
    j = json.loads(out.stdout)
    desc = j.get("description") or ""
    ch = [{"start": c["start_time"], "title": c.get("title", "")} for c in (j.get("chapters") or [])] or stamps(desc)
    return {"id": vid, "url": j.get("webpage_url") or url, "title": j.get("title", ""),
            "channel": j.get("channel") or j.get("uploader") or "",
            "duration": j.get("duration") or 0, "upload_date": j.get("upload_date", ""),
            "chapters": ch,
            "description": (j.get("description") or "")[:3000], "view_count": j.get("view_count") or 0}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-query", type=int, default=12)
    args = ap.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    jobs = [(g, q) for g, qs in QUERIES.items() for q in qs]
    found: dict[str, dict] = {}
    with progress("catalog: search", len(jobs)) as bar, ThreadPoolExecutor(6) as ex:
        for (g, q), hits in zip(jobs, ex.map(lambda gq: search(gq[1], args.per_query), jobs)):
            for e in hits:
                d = e.get("duration") or 0
                vid = f"{SOURCE}_{e['id']}"
                if MIN_S <= d <= MAX_S and vid not in found:
                    found[vid] = {"genre": g, "query": q, "src_url": e.get("url") or e.get("webpage_url")}
            bar.step()
    ids = list(found)
    rows = []
    with progress("catalog: metadata", len(ids)) as bar, ThreadPoolExecutor(8) as ex:
        for vid, det in zip(ids, ex.map(lambda v: details(v, found[v]["src_url"]), ids)):
            if det:
                rows.append({**found[vid], **det})
            bar.step()
    with open(ROOT / f"candidates_{SOURCE}.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(rows)} candidates, {sum(bool(r['chapters']) for r in rows)} with chapters")


if __name__ == "__main__":
    main()
