"""Checks of finding the right song on YouTube, without the network.

Usage: python tools/test_ytfind.py
"""

import os
import sys
import tempfile
from pathlib import Path

os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="mydj-ytf-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mydj import ytfind as f, ytsource as y  # noqa: E402

I = "kJQP7kiw5Fk"
for u in (f"https://www.youtube.com/watch?v={I}", f"youtube.com/watch?v={I}&list=PLx&t=3", f"https://youtu.be/{I}?si=abc",
          f"m.youtube.com/watch?app=desktop&v={I}", f"https://music.youtube.com/watch?v={I}&feature=share",
          f"https://www.youtube.com/shorts/{I}?feature=share", f" https://youtube.com/live/{I}\n"):
    assert f.video_id(u) == I, u
for u in ("https://www.youtube.com/playlist?list=PL123", f"https://youtube.com.evil.net/watch?v={I}", f"https://www.youtube.com@evil.net/watch?v={I}",
          f"https://evil.net/?v={I}", "--exec=calc", I, f"file:///x?v={I}", f"https://www.youtube.com/watch?v={I}x", "https://[bad",
          "https://www.youtube.com/watch?v=../../../..", f"https://youtu.be/{I}/x", f"https://www.youtube.com/watch?v={I}\n--x", ""):
    assert f.video_id(u) is None, u


def row(n, title, channel="x", secs=200, views=1000, **k):
    return {"id": f"{n:011d}", "title": title, "channel": channel, "duration": secs, "views": views, "verified": False, "live": False, **k}


def first(q, *rows):
    f._read = lambda text: list(rows)
    return [int(r["id"]) for r in f.find(q)]


SONG = row(1, "FIKI ft. SALI OKKA - EGATI MATSKATA / ФИКИ - Егати мацката (Official Video)", views=9_000_000)
OTHERS = [row(2, "Fiki - Egati matskata (Live)", views=90_000_000), row(3, "Egati matskata Fiki SPED UP"), row(4, "Fiki - Egati matskata KARAOKE"),
          row(5, "Fiki Egati matskata remix 2027"), row(6, "Fiki Egati matskata reaction"), row(7, "Fiki Egati matskata", secs=3600),
          row(8, "Fiki Egati matskata", live=True), row(9, "Fiki - Coca-Cola")]
for q in ("fiki egati matskata", "egati mackata fiki", "ЕГАТИ МАЦКАТА фики", "egati mackata"):
    got = first(q, *OTHERS, SONG)
    assert got[0] == 1, (q, got)
    assert not {7, 8} & set(got), "too long and live are never offered"
assert first("fiki egati matskata live", *OTHERS, SONG)[0] == 2, "asked for the live one"
assert first("egati matskata remix", *OTHERS, SONG)[0] == 5
assert first("dum tak", row(1, "Eli - Dum Tak", "Eli"), row(2, "Eli - Dum Tak (Lyrics)", "Eli"), row(3, "Eli Dum Tak audio", "Eli"), row(4, "Medi - Dum tak", "Medi"))[2] == 4, "other songs before a third copy"
assert first("   ") == [] and first("\u200b!!") == []
asked = []
f._read = lambda text: asked.append(text) or []
assert f.find("voayor na diona pesen") == [] and len(asked) <= 4, asked

# Songs for addons: looked up first, and refused when they are not a song.
y.time.sleep = lambda s: None
made = {}


class Fake:
    def __init__(self, size):
        self.size, self.job = size, None

    def submit(self, url, st):
        made["url"] = url
        d = Path(st["download_dir"]); d.mkdir(parents=True)
        (d / "a.mp3").write_bytes(b"x" * self.size)
        self.job = {"id": 1, "status": "done", "percent": 100, "files": [str(d / "a.mp3")]}
        return {"id": 1}

    def list_jobs(self):
        return [self.job] if self.job else []


def fetch(vid, looked, size=1000):
    seen = {}
    made.clear()
    f.video = looked
    y._connect = lambda: (None, fake)
    fake = Fake(size)
    y.fetch([], Path(os.environ["LOCALAPPDATA"]) / "lib", on_status=lambda m: None, on_item=lambda it: seen.update(it),
            songs=[{"id": vid, "title": "from the addon", "channel": ""}], strict=True)
    return seen


def no(vid):
    raise RuntimeError("That is a live stream, not a song.")


ok = lambda v: {"id": v, "title": "Hop", "channel": "Azis", "duration": 200}  # noqa: E731
it = fetch(I, ok)
assert it["status"] == "done" and Path(it["files"][0]).name == "Azis - Hop.mp3" and made["url"] == f"https://www.youtube.com/watch?v={I}", it
it = fetch(I, no)
assert it["status"] == "error" and "live stream" in it["error"] and not made, "nothing was asked of the downloader"
assert fetch("--exec=calc", ok) == {} and not made
assert fetch(I, ok, size=f.MOST_BYTES + 1)["status"] == "error"
print("ok")
