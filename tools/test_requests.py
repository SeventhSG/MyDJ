"""Requests: a wanted song goes in front of background work, lands behind the next song, and the
swap changes nothing that was already handed to the player.

Run: python tools/test_requests.py"""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from mydj import analysis, gpu, livemix, planner_vocal, serve, ytfind, ytsource  # noqa: E402
from mydj.render import SR  # noqa: E402


class Quiet:
    def event(self, *a, **k): pass
    def send(self, *a, **k): pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.enterContext(mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp)}))
        self.s = serve.Session(Quiet())


class Priority(Base):
    def test_a_request_passes_the_queue_and_the_interrupted_song_is_redone(self):
        done, tries, started = [], [], threading.Event()

        def analyze_file(p):
            tries.append(p)
            if p == "slow" and tries.count("slow") == 1:
                started.set()
                gpu._now.update(kind="stems", label="slow", device="cpu", share=0.1)
                until = time.time() + 20
                while gpu._bumped != "slow" and time.time() < until:
                    time.sleep(0.01)
                gpu._now.clear()
                gpu._bumped = None
                raise gpu.Preempted
            done.append(p)
            return NS(path=p)

        with (mock.patch.object(analysis, "analyze_file", analyze_file), mock.patch.object(gpu, "_stop"),
              mock.patch.object(planner_vocal, "load_context", lambda ta: ta), mock.patch.object(serve, "track_info", lambda ta: {"path": ta.path})):
            bg = threading.Thread(target=self.s.analyze, args=(["slow", "b", "c"],))
            bg.start()
            self.assertTrue(started.wait(5))
            self.s.analyze_first(["wanted"])
            bg.join(10)
        self.assertEqual(done, ["wanted", "slow", "b", "c"])
        self.assertFalse(self.s._waiting or self.s.compute.locked())

    def test_the_card_and_the_own_song_are_left_alone(self):
        for job in ({"kind": "stems", "label": "x", "device": "gpu", "share": 0.1}, {"kind": "stems", "label": "x", "device": "cpu", "share": 0.9},
                    {"kind": "stems", "label": "want", "device": "cpu", "share": 0.1}, {"kind": "words s", "label": "x", "device": "cpu", "share": 0.1}, {}):
            with mock.patch.object(gpu, "_now", job), mock.patch.object(gpu, "_stop") as stop:
                self.assertFalse(gpu.make_way("want"), job)
                stop.assert_not_called()

    def test_a_failed_song_keeps_a_title(self):
        with mock.patch.object(analysis, "analyze_file", side_effect=ValueError("broken")):
            self.assertEqual(self.s.analyze(["C:/m/A - B.mp3"])[0]["title"], "A - B")

    def test_a_folder_inside_another_lists_songs_once(self):
        (self.tmp / "m" / "in").mkdir(parents=True)
        (self.tmp / "m" / "in" / "a.mp3").write_bytes(b"x")
        (self.tmp / "m" / "b.mp3").write_bytes(b"x")
        with mock.patch.object(self.s, "learn_later"), mock.patch.object(self.s, "prune_cache"):
            r = serve.handle(self.s, "library.scan", {"folders": [str(self.tmp / "m"), str(self.tmp / "m" / "in")]})
        self.assertEqual(sorted(Path(f).name for f in r["files"]), ["a.mp3", "b.mp3"])


def deck(name, start, end, out=0):
    return NS(ta=name, name=name, g_start=start, t_last=end, loops=[], platters=[], out=out)


class Placement(Base):
    """Songs of 100 s, mixed for 10: a at 0, b at 90, c at 180, d at 270."""

    def setUp(self):
        super().setUp()
        self.set_audio = lambda d: np.zeros((int(100 * SR), 2), np.float32)
        self.enterContext(mock.patch.object(serve, "_deck_key", lambda d: {"n": d.name, "out": d.out}))
        self.enterContext(mock.patch.object(serve, "deck_file", lambda d: serve.cache_root() / f"deck_{d.name}_{d.out}.f32"))
        self.enterContext(mock.patch.object(livemix, "build_live_mix", self.build))
        self.enterContext(mock.patch.object(self.s, "_tl", lambda m: {}))
        self.enterContext(mock.patch.object(self.s, "_whole", lambda o: {}))
        self.enterContext(mock.patch.object(self.s, "_moods", lambda o: None))
        self.enterContext(mock.patch.object(self.s, "prerender"))
        self.enterContext(mock.patch.object(self.s, "_judge_ready"))
        self.enterContext(mock.patch.object(self.s, "_carry_verdicts"))
        self.enterContext(mock.patch.object(self.s, "_prepare_file", self.prepare))
        self.s.order = list("abcd")
        for p in "abcdw":
            self.s.tracks[p] = self.s.ctx[p] = p
        self.s.mix = self.build(list("abcd"), [], "normal")
        for i, d in enumerate(self.s.mix.decks):
            self.s.deck_files[i] = serve._deck_meta(self.prepare(i, d), d)
        self.s.streaming = True

    def build(self, tracks, ctx, mood, reuse=None, **k):
        # A song's render depends on what it mixes into.
        return NS(decks=[deck(n, 90.0 * i, 90.0 * i + 100, tracks[i + 1] if i + 1 < len(tracks) else "-") for i, n in enumerate(tracks)], transitions=[])

    def prepare(self, i, d, trial=False):
        f = serve.deck_file(d)
        self.set_audio(d).tofile(f)
        f.with_suffix(".json").write_text(json.dumps({"start_rel": 0, "frames": 100 * SR}), encoding="utf-8")
        return f

    def ask(self, now, ahead=40.0):
        self.s.play_t, self.s.next_chunk_t = now, now + ahead
        r = self.s.request("w")["request"]["after"]
        return r, "".join(self.s.order)

    def test_behind_the_next_song(self):
        self.assertEqual(self.ask(5.0), (2, "abwcd"))

    def test_also_when_the_next_song_is_about_to_start(self):
        self.assertEqual(self.ask(60.0), (2, "abwcd"))

    def test_later_when_that_would_be_heard(self):
        self.set_audio = lambda d: np.full((int(100 * SR), 2), 0.1 if d.out == "w" else 0.0, np.float32)
        self.assertEqual(self.ask(60.0), (3, "abcwd"))

    def test_a_song_that_joined_meanwhile_is_kept(self):
        real, once = self.build, []

        def build(tracks, *a, **k):
            if not once:
                once.append(1)
                self.s.order = list("abcde")
                self.s.ctx["e"] = self.s.tracks["e"] = "e"
                self.s.mix = real(list("abcde"), [], "normal")
            return real(tracks, *a, **k)

        with mock.patch.object(livemix, "build_live_mix", build):
            self.assertEqual(self.ask(5.0), (2, "abwcde"))


class Downloads(Base):
    def test_a_full_disk_is_named(self):
        with mock.patch.object(ytsource.shutil, "disk_usage", return_value=NS(free=100 * 2 ** 20)):
            seen = []
            with self.assertRaisesRegex(RuntimeError, r"Not enough space on .*100 MB left.*Free at least 412 MB"):
                ytsource.fetch(["a song"], self.tmp / "music", on_item=seen.append, on_status=lambda m: None)
            self.assertEqual(len(seen), 1)            # listed first, so its line shows why

    def engine(self, main: str):
        root = self.tmp / "My Apps" / "YT7th"
        root.mkdir(parents=True)
        (root / "main.py").write_text(main, encoding="utf-8")
        ec = NS(_base_url=lambda s: "x", EngineClient=lambda u, t: (u, t), _health=lambda u, timeout: True,
                _read_state=lambda: {"token": "t"} if (root / "up").exists() else None)
        return ec, mock.patch.dict(os.environ, {"MYDJ_YT7TH_DIR": str(root), "YT7TH_ENGINE_CMD": ""})

    def test_starts_from_a_path_with_a_space(self):
        ec, env = self.engine("import pathlib, sys, time\nassert sys.argv[1] == '--serve'\npathlib.Path(__file__).with_name('up').touch()\ntime.sleep(1)\n")
        with env:
            self.assertEqual(ytsource._start_engine(ec), ("x", "t"))

    def test_an_engine_that_dies_is_tried_twice_and_logged(self):
        ec, env = self.engine("raise SystemExit('no such module')\n")
        with env, mock.patch.object(ytsource.sys, "stderr") as err, self.assertRaisesRegex(RuntimeError, "did not start"):
            ytsource._start_engine(ec)
        text = "".join(str(c.args[0]) for c in err.write.call_args_list)
        self.assertEqual(text.count("no such module"), 2)

    def test_a_video_is_looked_up_once(self):
        info = {"title": "T", "channel": "C", "duration": 200}
        with mock.patch.object(ytsource, "_extract", return_value=info) as ask, mock.patch.dict(ytfind._seen, clear=True):
            self.assertEqual(ytfind.video("abcdefghijk"), ytfind.video("abcdefghijk"))
            self.assertEqual(ask.call_count, 1)


if __name__ == "__main__":
    unittest.main()
