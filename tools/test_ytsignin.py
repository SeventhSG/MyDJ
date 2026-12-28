"""Checks of the YouTube sign-in and the bot block: no network, no real browser, no real cookies.

Usage: python tools/test_ytsignin.py
"""

import io
import json
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="mydj-signin-"))
for var in ("LOCALAPPDATA", "APPDATA", "HOME", "USERPROFILE", "XDG_CONFIG_HOME"):
    os.environ[var] = str(TMP / var)          # nothing of this computer's browsers is in reach
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import yt_dlp  # noqa: E402
from mydj import ytsignin as s  # noqa: E402
from mydj import ytsource as y  # noqa: E402

y.time.sleep = lambda _: None
BOT = "ERROR: [youtube] abc: Sign in to confirm you\u2019re not a bot. Use --cookies-from-browser or --cookies for the authentication."


def refused(fn, *a):
    try:
        fn(*a)
    except (ValueError, RuntimeError) as e:
        return str(e)
    raise AssertionError(f"accepted: {a}")


# --- what an error means ---
assert s.trouble(BOT) == "blocked"
assert s.trouble("Could not read your browser cookies. Close the browser fully") == "unreadable"
assert s.trouble("failed to load cookies") == "unreadable"
assert s.trouble("Failed to decrypt with DPAPI") == "unreadable"
assert s.trouble("HTTP Error 403: Forbidden") is None
assert s.trouble("This video is age-restricted.") is None

# --- browsers: only those with a profile that has cookies, on each system ---
real = sys.platform
for platform in ("win32", "darwin"):
    sys.platform = platform
    home = TMP / platform
    os.environ.update(LOCALAPPDATA=str(home / "local"), APPDATA=str(home / "roaming"), HOME=str(home), USERPROFILE=str(home))
    Path.home = classmethod(lambda cls, h=home: h)
    assert s.installed() == []
    (s._roots("chrome")[0] / "Default" / "Network").mkdir(parents=True)
    (s._roots("chrome")[0] / "Default" / "Network" / "Cookies").write_bytes(b"")
    (s._roots("edge")[0] / "Default").mkdir(parents=True)                      # installed, never signed in
    (s._roots("firefox")[0] / "x.default").mkdir(parents=True)
    (s._roots("firefox")[0] / "x.default" / "cookies.sqlite").write_bytes(b"")
    assert s.installed() == ["chrome", "firefox"], (platform, s.installed())
sys.platform = real
os.environ["LOCALAPPDATA"] = str(TMP / "LOCALAPPDATA")
s.installed = lambda: ["chrome", "firefox"]

# --- the cookies.txt file ---
SECRET = "SECRETVALUE123"
line = lambda domain: "\t".join([domain, "TRUE", "/", "TRUE", "2147483647", "SID", SECRET])
good = TMP / "cookies.txt"
good.write_text("# Netscape HTTP Cookie File\n#HttpOnly_" + line(".youtube.com") + "\n", encoding="utf-8")
assert s.check_file(str(good)) == str(good)
for name, body in [("plain.txt", line(".youtube.com")), ("other.txt", "# Netscape HTTP Cookie File\n" + line(".evilyoutube.com")),
                   ("cookies.json", "# Netscape HTTP Cookie File\n" + line(".youtube.com"))]:
    (TMP / name).write_text(body, encoding="utf-8")
    assert SECRET not in refused(s.check_file, str(TMP / name))
(TMP / "bin.txt").write_bytes(b"\xff\xfe\x00")
for bad in (str(TMP / "bin.txt"), str(TMP / "none.txt"), str(TMP), "cookies.txt", "\\\\host\\share\\c.txt", "//host/share/c.txt",
            str(good) + "\x00", "", None, 5):
    refused(s.check_file, bad)

# --- off by default, chosen, stopped ---
assert not s.status()["on"] and s.ydl_opts() == {}
OFF = {"cookies_browser": "none", "cookies_file": ""}
assert s.engine_settings() == OFF
for bad in ({"browser": "safari"}, {"browser": "chrome; calc"}, {"browser": "firefox:/tmp/x"}, {"browser": "edge"}, {"file": "x"}):
    refused(s.change, bad)
assert not s.status()["on"]
y.save_settings({"library": "L"})
assert s.change({"browser": "firefox"})["browser"] == "firefox"
assert s.engine_settings() == {"cookies_browser": "firefox", "cookies_file": ""} and s.ydl_opts() == {"cookiesfrombrowser": ("firefox",)}
assert s.change({"file": str(good)})["file"] == str(good)
assert s.engine_settings() == {"cookies_browser": "none", "cookies_file": str(good)}
assert isinstance(s.ydl_opts()["cookiefile"], io.StringIO)
saved = y.settings_path().read_text(encoding="utf-8")
assert SECRET not in saved and json.loads(saved)["library"] == "L"
y.save_settings({"youtube_signin": {"browser": "--exec"}})
assert not s.status()["on"] and s.engine_settings() == OFF
assert s.change({"off": True})["on"] is False and "youtube_signin" not in y.load_settings()

# --- the downloader reads these two settings as meant (YT7th's own code, read only) ---
sys.path.insert(0, str(ROOT.parent / "YT7th"))
from yt7th_engine.auth import cookie_opts  # noqa: E402

s.change({"browser": "chrome"})
assert cookie_opts(s.engine_settings()) == {"cookiesfrombrowser": ("chrome",)}
s.change({"file": str(good)})
assert cookie_opts(s.engine_settings()) == {"cookiefile": str(good)}
s.change({"off": True})
assert cookie_opts(s.engine_settings()) == {}


# --- downloads ---
class Fake:
    def __init__(self, error=BOT):
        self.sent, self.error = [], error

    def submit(self, url, st):
        self.sent.append((url, st))
        return {"id": len(self.sent)}

    def cancel(self, j):
        pass

    def list_jobs(self):
        return [{"id": k + 1, "status": "error", "percent": 0, "error": self.error} for k in range(len(self.sent))]


def run(queries, fake, **kw):
    seen = {}
    y._connect = lambda: (None, fake)
    y.fetch(queries, TMP / "lib", on_status=lambda m: None, on_item=lambda it: seen.__setitem__(it["i"], it), **kw)
    return [seen[k] for k in sorted(seen)]


y._video_name = lambda url: "Artist - Linked"
link = "https://youtu.be/kJQP7kiw5Fk"
f = Fake()
it = run(["Tarkan Dudu", link], f)
assert len(f.sent) == 2, "a block is not retried"
assert [i["error"] for i in it] == [s.BLOCKED] * 2 and all(i["blocked"] for i in it)
assert [i["title"] for i in it] == ["Tarkan Dudu", "Artist - Linked"]
assert all(st["cookies_browser"] == "none" and st["cookies_file"] == "" for _, st in f.sent), "off: nothing goes"
s.change({"browser": "firefox"})
f = Fake()
it = run(["Tarkan Dudu", "https://soundcloud.com/a/b"], f)
assert f.sent[0][1]["cookies_browser"] == "firefox"
assert f.sent[1][1]["cookies_browser"] == "none", "never for another site"
assert it[0]["error"] == s.BLOCKED_SIGNED
f = Fake()
it = run(["Tarkan Dudu"], f, signin=False)                                   # a phone's request
assert f.sent[0][1]["cookies_browser"] == "none" and it[0]["error"] == s.BLOCKED
it = run(["Tarkan Dudu"], Fake("failed to load cookies from C:/Users/x/cookies.txt"))
assert it[0]["error"] == s.UNREADABLE and it[0]["blocked"]
f = Fake("HTTP Error 403")
it = run(["Tarkan Dudu"], f)
assert len(f.sent) == y.ATTEMPTS and not it[0].get("blocked")


# --- lists and searches ---
class YDL:
    calls, anonymous, signed = [], BOT, None

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, target, download):
        assert download is False
        used = "cookiefile" in self.opts or "cookiesfrombrowser" in self.opts
        YDL.calls.append(used)
        err = YDL.signed if used else YDL.anonymous
        if err:
            raise yt_dlp.utils.DownloadError(err)
        return {"title": "L", "entries": iter([{"id": "kJQP7kiw5Fk", "title": "Song", "channel": "A"},
                                               {"url": "https://api.soundcloud.com/tracks/1", "webpage_url": "https://soundcloud.com/a/s",
                                                "title": "S", "uploader": "U", "duration": 200},
                                               {"webpage_url": "https://soundcloud.com/a/preview", "duration": 30},
                                               {"webpage_url": "https://evil.example/x", "duration": 200}])}


yt_dlp.YoutubeDL = YDL
listing = "https://www.youtube.com/playlist?list=PLabc"
for call in (lambda **kw: y.search("x", **kw), lambda **kw: y.playlist(listing, **kw)):
    s.change({"off": True})
    YDL.calls, YDL.signed = [], None
    assert refused(call) == s.BLOCKED and YDL.calls == [False]
    s.change({"browser": "firefox"})
    YDL.calls = []
    assert call() and YDL.calls == [False, True]
    YDL.calls = []
    assert refused(lambda: call(signin=False)) == s.BLOCKED and YDL.calls == [False]
    YDL.signed = BOT
    assert refused(call) == s.BLOCKED_SIGNED
    YDL.signed = "failed to load cookies /home/x/secret"
    assert refused(call) == s.UNREADABLE
    YDL.anonymous, YDL.calls = None, []
    assert call() and YDL.calls == [False], "not blocked: the sign-in is never touched"
    YDL.anonymous = BOT
YDL.anonymous = "ERROR: something with a path /x"
assert "path" not in refused(y.search, "x")
assert "playlist" in refused(y.playlist, listing) or "did not answer" in refused(y.playlist, listing)
YDL.anonymous, YDL.calls = None, []
assert [r["url"] for r in y.soundcloud("x")] == ["https://soundcloud.com/a/s"] and YDL.calls == [False]
print("ok")
