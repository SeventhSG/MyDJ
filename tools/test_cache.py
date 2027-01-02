"""The Clear cache button: only what MyDJ can make again goes, links are never followed.

Run: python tools/test_cache.py"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from mydj import cachefolder, serve  # noqa: E402

FP = "0123456789abcdef" * 2


def junction(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


class Quiet:
    def event(self, *a, **k): pass
    def send(self, *a, **k): pass


class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = self.tmp / "local" / "MyDJ"
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "local")}))
        self.gone, self.kept = [], []
        for d in ("analysis", "live", "clips", "downloads", "uv-cache", "sounds", "saved_sets", "models", "addons", "offline", "engine"):
            (self.base / d).mkdir(parents=True)
        # The stems live on another drive, behind a junction.
        self.far = self.tmp / "other drive"
        self.far.mkdir()
        junction(self.base / "stems", self.far)
        # A link inside the cache points at the user's music.
        self.music = self.tmp / "music"
        self.put(self.music / "song.mp3", False)
        self.put(self.music / f"{FP}_vocals.flac", False)
        for f in (self.far / f"{FP}_vocals.flac", self.far / f"{FP}_drums.flac", self.far / f"{FP}_drumlvl.json",
                  self.base / "analysis" / f"{FP}.json", self.base / "analysis" / f"{FP}.wave6.npy",
                  self.base / "live" / "deck_abc.f32", self.base / "live" / "chunk_1_000.f32",
                  self.base / "clips" / FP / "part" / "a.wav", self.base / "downloads" / "12-34" / "x.part",
                  self.base / "uv-cache" / "wheels" / "a" / "b.whl", self.base / "uv-cache" / "CACHEDIR.TAG"):
            self.put(f, True)
        for f in (self.far / "my notes.txt", self.base / "analysis" / "readme.txt", self.base / "clips" / "my video.mp4",
                  self.base / "ratings.jsonl", self.base / "judge.jsonl", self.base / "feedback.jsonl", self.base / "settings.json",
                  self.base / "order-normal.json", self.base / "move_model.pkl", self.base / "relay.key",
                  self.base / "sounds" / "Air horn.mp3", self.base / "saved_sets" / "a.json", self.base / "models" / "htdemucs.onnx",
                  self.base / "addons" / "config.json", self.base / "offline" / "a.json", self.base / "engine" / "uv.exe"):
            self.put(f, False)
        junction(self.base / "clips" / FP / "link", self.music)
        junction(self.base / "live" / "deck_link", self.music)
        junction(self.base / "downloads" / "56-78", self.music)

    def put(self, f: Path, cache: bool) -> None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 1000)
        (self.gone if cache else self.kept).append(f)

    def check(self, cleared: bool) -> None:
        for f in self.kept:
            self.assertTrue(f.is_file(), f)
        for f in self.gone:
            self.assertEqual(f.exists(), not cleared, f)

    def test_measures_then_clears_only_the_cache(self):
        self.assertEqual(cachefolder.size(True)["bytes"], 1000 * len(self.gone))
        self.check(False)
        r = cachefolder.clear(True)
        self.assertEqual((r["bytes"], r["files"], r["failed"]), (1000 * len(self.gone), len(self.gone), 0))
        self.check(True)
        self.assertTrue(os.path.isjunction(self.base / "stems") or (self.base / "stems").is_symlink())
        self.assertEqual(cachefolder.size(True)["bytes"], 0)

    def test_installer_cache_waits_for_the_install(self):
        cachefolder.clear(False)
        self.assertTrue((self.base / "uv-cache" / "CACHEDIR.TAG").exists())

    def test_nothing_there(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "empty")}):
            self.assertEqual(cachefolder.clear(True)["files"], 0)

    def test_a_file_in_use_is_reported(self):
        with patch.object(cachefolder.os, "unlink", side_effect=PermissionError(13, "Access is denied")):
            r = cachefolder.clear(True)
        self.assertEqual((r["bytes"], r["failed"], r["why"]), (0, len(self.gone), "Access is denied"))

    def test_refuses_while_in_use(self):
        s = serve.Session(Quiet())
        # Starting the engine drops chunk files itself.
        self.gone = [f for f in self.gone if not f.name.startswith("chunk_")]
        s.mix = object()
        with self.assertRaisesRegex(ValueError, "on the decks"):
            serve.handle(s, "cache.clear", {})
        s.mix = None
        s.running = {"deck.import": 1}
        with self.assertRaisesRegex(ValueError, "importing"):
            serve.handle(s, "cache.clear", {})
        s.running = {"deck.import": 0}
        s.compute.acquire()
        with self.assertRaisesRegex(ValueError, "listening to a song"):
            serve.handle(s, "cache.clear", {})
        self.assertTrue(s._held())                 # the learner lets the next try through
        self.check(False)
        s.compute.release()
        s.tracks["a"] = s.ctx["a"] = object()
        with patch.object(serve.os.path, "exists", return_value=True):
            self.assertGreater(serve.handle(s, "cache.clear", {})["bytes"], 0)
        self.assertFalse(s.tracks or s.ctx or s._held() or s.compute.locked())
        self.check(True)

    def test_an_import_does_not_start_during_a_clear(self):
        s = serve.Session(Quiet())
        s._clear_on = True
        with self.assertRaisesRegex(ValueError, "clearing its cache"):
            serve.tracked(s, "deck.import", {})
        s._clear_on = False
        with patch.object(serve, "handle", side_effect=lambda s, c, a: dict(s.running)):
            self.assertEqual(serve.tracked(s, "deck.import", {}), {"deck.import": 1})
        self.assertEqual(s.running, {"deck.import": 0})


if __name__ == "__main__":
    unittest.main()
