"""Checks of the YouTube part that need no network: links, names, files, cancelling, retries.

Usage: python tools/test_ytsource.py
"""

import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="mydj-yt-"))
os.environ["LOCALAPPDATA"] = str(TMP)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mydj import ytsource as y  # noqa: E402

y.time.sleep = lambda s: None
L = "PLabcdef-_1"
assert y.list_link(f"https://www.youtube.com/playlist?list={L}&si=x") == (f"https://www.youtube.com/playlist?list={L}", y.LIST_MAX)
assert y.list_link(f"https://music.youtube.com/watch?v=kJQP7kiw5Fk&list={L}")[0] == f"https://music.youtube.com/playlist?list={L}"
assert y.list_link("https://youtu.be/kJQP7kiw5Fk?list=RDkJQP7kiw5Fk") == ("https://www.youtube.com/watch?v=kJQP7kiw5Fk&list=RDkJQP7kiw5Fk", y.MIX_MAX)
assert y.list_link("https://www.youtube.com/@Some.Artist/featured")[0] == "https://www.youtube.com/@Some.Artist/videos"
for bad in ("https://youtube.com.evil.net/playlist?list=PL12", "http://127.0.0.1/playlist?list=PL12", "file:///c:/x?list=PL12",
            "https://www.youtube.com@evil.net/playlist?list=PL12", "https://www.youtube.com/watch?v=kJQP7kiw5Fk", "Tarkan - Dudu", "", "https://[bad"):
    assert y.list_link(bad) is None, bad
assert y.song_name("Toxic", "Britney Spears") == "Britney Spears - Toxic"
assert y.song_name("VOGUE (feat. X) [Official Video]", "Don Toliver") == "Don Toliver - VOGUE (feat. X)"
assert y.song_name("Don Toliver - VOGUE (Official Music Video)", "Don Toliver") == "Don Toliver - VOGUE"
assert y.song_name("Song (Live)", "A") == "A - Song (Live)"
for bad in ("../../x", "..\\..\\x", "C:\\Windows\\x", "a/b", "nul", "...", "\x00"):
    n = y.safe_name(bad)
    assert n and not set(n) & set('\\/:\x00') and n not in (".", "..") and n.lower() != "nul", (bad, n)


class Fake:
    """Stands in for the YT7th engine: one song at a time; what each does is set by its id."""

    def __init__(self, stop_at=None):
        self.jobs, self.n, self.stop_at, self.tried = {}, 0, stop_at, {}

    def submit(self, url, st):
        self.n += 1
        self.jobs[self.n] = {"id": self.n, "url": url, "dir": st["download_dir"], "status": "queued", "percent": 0}
        return {"id": self.n}

    def cancel(self, j):
        self.jobs[j]["status"] = "cancelled"

    def list_jobs(self):
        for j in self.jobs.values():
            if j["status"] == "queued":
                v = j["url"][-11:]
                self.tried[v] = self.tried.get(v, 0) + 1
                if v.startswith("bad") or (v.startswith("odd") and self.tried[v] < 3):
                    j.update(status="error", error="HTTP 403")
                else:
                    d = Path(j["dir"]); d.mkdir(parents=True)
                    f = d / "Same title.mp3"; f.write_bytes(v.encode() * (1000 + 100 * int(v[-1])))
                    j.update(status="done", percent=100, files=[str(f)])
                if self.stop_at == self.n_done():
                    y.cancel("b")
                break
        return [dict(j) for j in self.jobs.values()]

    def n_done(self):
        return sum(j["status"] == "done" for j in self.jobs.values())


def run(ids, fake, **kw):
    seen = {}
    y._connect = lambda: (None, fake)
    lib = TMP / "lib"
    got = y.fetch([], lib, on_status=lambda m: None, on_item=lambda it: seen.__setitem__(it["i"], it), batch="b",
                  songs=[{"id": v, "title": t, "channel": c} for v, t, c in ids], **kw)
    return got, [seen[k] for k in sorted(seen)]


got, it = run([("aaaaaaaaaa1", "Intro", "A"), ("aaaaaaaaaa2", "Intro", "B"), ("aaaaaaaaaa3", "Intro", "B"), ("badbadbadb1", "X", "C"),
               ("oddoddoddo1", "Y", "D"), ("../../etc/x", "Z", "E")], Fake())
assert [f.name for f in got] == ["A - Intro.mp3", "B - Intro.mp3", "B - Intro (2).mp3", "D - Y.mp3"], got
assert [i["status"] for i in it] == ["done", "done", "done", "error", "done"], it
again, _ = run([("aaaaaaaaaa1", "Intro", "A")], Fake())
assert again == got[:1], "the same song again keeps its one file"
_, it = run([(f"aaaaaaaaaa{k}", f"S{k}", "Q") for k in range(6)], Fake(stop_at=2))
assert [i["status"] for i in it] == ["done", "done"] + ["cancelled"] * 4, it


class Slow(Fake):
    """The first song takes ages and is still going; the others only wait."""

    def list_jobs(self):
        for j in self.jobs.values():
            if j["status"] == "queued" and not any(k["status"] == "downloading" for k in self.jobs.values()):
                j.update(status="downloading", percent=1)
                break
        t[0] += 100
        return [dict(j) for j in self.jobs.values()]


t = [1e9]
real, y.time.time = y.time.time, lambda: t[0]
_, it = run([("aaaaaaaaaa1", "a", "A"), ("aaaaaaaaaa2", "b", "B")], Slow(), timeout=500)
y.time.time = real
assert it[0]["status"] == "error" and "timed out" in it[0]["error"]
assert not list((TMP / "lib").glob("*.part")) and not list((TMP / "MyDJ" / "downloads").iterdir()), "nothing left behind"


# A disk that fills up while songs arrive: what is there stays, the rest ends at once with the reason.
class Filling(Fake):
    def list_jobs(self):
        out = super().list_jobs()
        for j in out:
            if j["status"] == "done" and j["id"] == 2:
                j.update(status="error", error="ERROR: unable to write data: [Errno 28] No space left on device")
        return out


fake = Filling()
got, it = run([(f"ccccccccca{k}", f"F{k}", "Q") for k in range(1, 5)], fake)
assert [i["status"] for i in it] == ["done", "error", "error", "error"], it
assert all("Free" in i["error"] and "space" in i["error"] for i in it[1:]), it
assert fake.tried == {"ccccccccca1": 1, "ccccccccca2": 1}, "no second try"
usage, clock = y.shutil.disk_usage, y.time.monotonic
y.shutil.disk_usage = lambda p: type("U", (), {"free": (600 if ticks[0] < 40 else 90) * 2 ** 20})()
ticks = [0.0]
y.time.monotonic = lambda: ticks.__setitem__(0, ticks[0] + 5) or ticks[0]
got, it = run([(f"ddddddddda{k % 10}", f"G{k}", "Q") for k in range(10)], Fake())
assert it[0]["status"] == "done" and it[-1]["status"] == "error" and "Not enough space" in it[-1]["error"], it
y.shutil.disk_usage, y.time.monotonic = usage, clock

# The engine does not start: every song says so, also on the phone, which only sees these reports.
seen = {}
y._connect = lambda: (_ for _ in ()).throw(RuntimeError("YT7th did not start"))
try:
    y.fetch(["one", "two"], TMP / "lib", on_status=lambda m: None, on_item=lambda i: seen.__setitem__(i["i"], i))
    raise AssertionError("no error")
except RuntimeError:
    assert [(i["status"], i["error"]) for i in seen.values()] == [("error", "YT7th did not start")] * 2, seen

# What a crash left behind goes after a day; nobody else's files do.
d, lib = TMP / "MyDJ" / "downloads" / "123-456", TMP / "lib"
(d / "0").mkdir(parents=True)
mine, fresh, other = lib / ".123-456.part", lib / ".123-789.part", lib / ".notes.part"
for f in (mine, fresh, other):
    f.write_bytes(b"x")
for f in (mine, other, d):
    os.utime(f, (1e9, 1e9))
y._sweep(lib)
assert not d.exists() and not mine.exists() and fresh.exists() and other.exists()
fresh.unlink(); other.unlink()
assert not list(lib.glob("*.part"))
print("ok")
