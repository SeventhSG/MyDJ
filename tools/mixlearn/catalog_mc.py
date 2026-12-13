"""Step 1b: find DJ mixes on Mixcloud for every genre (its public search API, no login).

Mixcloud is where DJs post mixes, with the DJ's own genre tags. 2025-2026 mixes come first;
where a genre has too few recent ones (Turkish and Greek pop), older mixes fill the gap, since
the craft of mixing does not change by the year.

    .venv/Scripts/python.exe -I tools/mixlearn/catalog_mc.py [--per-genre 10]

Writes %LOCALAPPDATA%/MyDJ/mixlearn/candidates_mc.jsonl.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from catalog import MAX_S, MIN_S  # noqa: E402
from common import ROOT, progress  # noqa: E402

QUERIES = {
    "house": ["house mix 2026", "tech house mix 2026", "house dj set 2025"],
    "afro_house": ["afro house mix 2026", "afro house 2025"],
    "techno": ["techno mix 2026", "melodic techno 2026"],
    "edm": ["edm mix 2026", "festival mix 2026"],
    "dnb": ["drum and bass mix 2026", "dnb mix 2025"],
    "hip_hop": ["hip hop mix 2026", "rap mix 2026", "hip hop mix 2025"],
    "rnb": ["rnb mix 2026", "r&b mix 2025"],
    "pop": ["pop mix 2026", "top 40 mix 2026", "pop remix mix 2025"],
    "latin": ["reggaeton mix 2026", "latin mix 2025"],
    "turkish": ["turkish pop mix", "türkçe pop mix", "turkish remix mix"],
    "greek": ["greek mix", "greek party mix", "greek pop mix"],
    "turkish_rap": ["turkish rap mix", "türkçe rap mix"],
    "amapiano": ["amapiano mix 2026", "amapiano mix 2025"],
    "chill": ["deep house mix 2026", "chill house mix 2025"],
    "dance": ["dance mix 2026", "club mix 2026", "party mix 2026"],
}
SKIP_WORDS = ("podcast", "interview", "talk", "radio show", "episode", "audiobook", "karaoke")


def get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "mixlearn/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def search(q: str, pages: int = 2) -> list[dict]:
    out, url = [], f"https://api.mixcloud.com/search/?q={urllib.parse.quote(q)}&type=cloudcast&limit=50"
    for _ in range(pages):
        try:
            d = get(url)
        except Exception:  # noqa: BLE001 - a failed page just ends this query
            break
        out += d.get("data", [])
        url = (d.get("paging") or {}).get("next")
        if not url:
            break
        time.sleep(0.5)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-genre", type=int, default=10)
    args = ap.parse_args()
    rows, seen = [], set()
    with progress("catalog: mixcloud", len(QUERIES), stage="catalog") as bar:
        for genre, qs in QUERIES.items():
            pool = []
            for q in qs:
                for c in search(q):
                    name = c.get("name", "")
                    d = c.get("audio_length") or 0
                    if c["key"] in seen or not (MIN_S <= d <= MAX_S) or any(w in name.lower() for w in SKIP_WORDS):
                        continue
                    seen.add(c["key"])
                    pool.append({"id": "mc_" + c["key"].strip("/").replace("/", "_"), "url": c["url"], "genre": genre,
                                 "query": q, "title": name, "channel": (c.get("user") or {}).get("name", ""),
                                 "duration": d, "created": c.get("created_time", "")[:10],
                                 "tags": [t["name"] for t in c.get("tags", [])], "plays": c.get("play_count", 0),
                                 "chapters": []})
                time.sleep(0.5)
            recent = sorted([p for p in pool if p["created"] >= "2025-01-01"], key=lambda p: -p["plays"])
            older = sorted([p for p in pool if p["created"] < "2025-01-01"], key=lambda p: -p["plays"])
            pick = (recent + older)[: args.per_genre]
            rows += pick
            bar.step(note=f"{genre}: {len(pick)} ({sum(p['created'] >= '2025-01-01' for p in pick)} from 2025-26)")
    with open(ROOT / "candidates_mc.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(rows)} mixes, {sum(r['created'] >= '2025-01-01' for r in rows)} from 2025-2026")


if __name__ == "__main__":
    main()
