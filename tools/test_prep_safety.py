"""Prep on a PC in trouble: no memory, a full disk, a helper that hangs. And decks that say how
far they are. No models and no sound: python tools/test_prep_safety.py"""

import contextlib
import io
import json
import os
import shutil
import sys
import threading
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from mydj import deckfile, genre, gpu, hardware, onnxrt, stems
from mydj.analysis import cache_dir, fingerprint

# Stands in for the helper: answers every job as MODE says.
FAKE = """
import sys, time, shutil, numpy as np
mode = sys.argv[1]
for line in sys.stdin:
    kind, src, dst, n = line.rstrip("\\n").split("\\t")
    print("at load 0 0 -", flush=True)
    if mode == "ok":
        print("at run 1 2 gpu", flush=True)
        np.save(dst, np.vstack([np.load(src)] * 2)); print("ok", flush=True); continue
    if mode == "hang":
        time.sleep(60)
    if mode == "crash":
        print("something broke deep down", file=sys.stderr, flush=True); sys.exit(7)
    if mode == "crash-oom":
        print("terminate: std::bad_alloc", file=sys.stderr, flush=True); time.sleep(.2); sys.exit(9)
    print(mode, flush=True); sys.exit(3)
"""
X = np.zeros((2, 44100), np.float32)


class Helper(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.script = Path(self.dir.name) / "fake.py"
        self.script.write_text(FAKE, encoding="utf-8")
        gpu._stop()
        gpu._cpu_only, gpu._failed_songs, gpu.on_step = False, 0, None
        self.log = io.StringIO()

    def tearDown(self):
        gpu._stop()
        gpu._cpu_only, gpu._failed_songs, gpu.on_step = False, 0, None
        self.dir.cleanup()

    def run_mode(self, mode, headroom=0.5, stall=30):
        starts = []
        real = gpu._start

        def start():
            starts.append(gpu._cpu_only)
            real()

        with (mock.patch.object(gpu, "COMMAND", [str(self.script), mode]), mock.patch.object(gpu, "_start", start),
              mock.patch.object(hardware, "memory_headroom_gb", lambda: headroom), mock.patch.object(gpu, "STALL_S", stall),
              mock.patch.object(gpu, "JOB_TIMEOUT_S", stall), mock.patch.object(gpu.time, "sleep", lambda s: None),
              contextlib.redirect_stderr(self.log)):
            try:
                return gpu.separate(X, "song.mp3"), starts
            except gpu.LowMemory as e:
                return e, starts

    def test_steps_reach_the_listener(self):
        seen = []
        gpu.on_step = lambda *a: seen.append(a)
        y, _ = self.run_mode("ok")
        self.assertEqual(y.shape, (4, 44100))
        self.assertIn(("song.mp3", "stems", "run", 1, 2, "gpu"), seen)

    def test_no_memory_stops_at_once(self):
        got, starts = self.run_mode("oom 0.3 RuntimeException: 8007000E Not enough memory resources")
        self.assertIsInstance(got, gpu.LowMemory)
        self.assertEqual(starts, [False])                 # one try, no CPU helper
        self.assertFalse(gpu._cpu_only)
        self.assertEqual(gpu._failed_songs, 0)            # and the engine does not take it over
        self.assertIn("8007000E", self.log.getvalue())
        self.assertIn("0x3", self.log.getvalue())
        self.assertIn("low on memory", str(got))

    def test_a_small_card_moves_to_the_cpu(self):
        got, starts = self.run_mode("oom 9.5 bad allocation", headroom=20)
        self.assertEqual(starts, [False, True])
        self.assertIsInstance(got, gpu.LowMemory)         # this fake fails on the CPU too

    def test_the_user_hears_that_the_cpu_took_over(self):
        for mode, k in (("oom 9.5 bad allocation", {}), ("crash", {})):
            said = []
            gpu._cpu_only, gpu._failed_songs = False, 0
            with mock.patch.object(gpu, "on_cpu", said.append):
                self.run_mode(mode, headroom=20, **k)
                self.run_mode(mode, headroom=20, **k)
            self.assertEqual(len(said), 1, mode)          # once, not for every song
            self.assertIn("processor does it from now on", said[0])

    def test_a_crash_leaves_its_reason_in_the_log(self):
        got, starts = self.run_mode("crash", headroom=20)
        self.assertIsNone(got)
        self.assertEqual(starts, [False] * gpu.MAX_TRIES + [True])
        self.assertIn("something broke deep down", self.log.getvalue())
        self.assertIn("0x7", self.log.getvalue())

    def test_a_crash_for_want_of_memory_is_recognised(self):
        got, starts = self.run_mode("crash-oom")
        self.assertIsInstance(got, gpu.LowMemory)
        self.assertEqual(len(starts), 1)

    def test_a_hung_card_is_given_up(self):
        got, starts = self.run_mode("hang", headroom=20, stall=2)
        self.assertIsNone(got)
        self.assertEqual(starts, [False] * gpu.MAX_HANGS + [True])
        self.assertIn("no sign of life", self.log.getvalue())

    def test_full_disk(self):
        def full(*a):
            raise OSError(28, "No space left on device")
        with mock.patch.object(gpu.np, "save", full):
            got, starts = self.run_mode("ok", headroom=20)
        self.assertIsInstance(got, gpu.DiskFull)
        self.assertEqual(starts, [])

    def test_models_are_freed_after_the_engine_ran_one(self):
        onnxrt._sessions["x"] = (1, None)
        self.assertEqual(gpu.here(lambda a: a, 5), 5)
        self.assertEqual(onnxrt._sessions, {})

        def boom():
            raise RuntimeError("bad allocation")
        with contextlib.redirect_stderr(self.log), self.assertRaises(gpu.LowMemory):
            gpu.here(boom)


class Memory(unittest.TestCase):
    def test_recognised(self):
        for e in ("8007000E Not enough memory resources are available", "bad allocation", MemoryError(),
                  "Failed to allocate memory for requested buffer of size 1", OSError(12, "x"),
                  "Unable to allocate 3.4 GiB for an array", "CUDA failed with error out of memory"):
            self.assertTrue(onnxrt.out_of_memory(e), e)
        for e in ("887A0005 The GPU device instance has been suspended", ValueError("shape"), OSError(2, "x"), "the download was damaged"):
            self.assertFalse(onnxrt.out_of_memory(e), e)


class Room(unittest.TestCase):
    def room(self, songs, free, headroom=20.0):
        usage = types.SimpleNamespace(free=int(free * 2**30))
        with (mock.patch.object(hardware.shutil, "disk_usage", lambda p: usage),
              mock.patch.object(hardware, "commit_free_gb", lambda: headroom),
              mock.patch.object(hardware, "page_file", lambda: ("C:", True))):
            return hardware.room_for(songs, tempfile.gettempdir())

    def test_enough(self):
        self.assertIsNone(self.room(19, 50))
        self.assertIsNone(self.room(0, 0.1))              # nothing new to learn

    def test_warns_and_stops(self):
        r = self.room(19, 1.5)
        self.assertFalse(r.stop)
        self.assertIn("Free at least 0.6 GB", r.message)
        self.assertTrue(self.room(19, 0.2).stop)

    def test_low_memory(self):
        r = self.room(1, 2.0, headroom=0.5)               # 0.5 GB and a page file that can grow by 1
        self.assertIn("low on memory (about 1.5 GB left", r.message)
        self.assertIn("free at least 3.0 GB on drive C:", r.message)

    def test_cards(self):
        for name, vendor, own in (("NVIDIA GeForce RTX 3050 Laptop GPU", 0x10DE, True), ("AMD Radeon(TM) Graphics", 0x1002, False),
                                  ("AMD Radeon RX 6600M", 0x1002, True), ("AMD Radeon 780M Graphics", 0x1002, False),
                                  ("AMD Radeon RX Vega 10 Graphics", 0x1002, False), ("AMD Radeon(TM) 610M", 0x1002, False),
                                  ("Radeon RX 580 Series", 0x1002, True), ("Intel(R) UHD Graphics 630", 0x8086, False),
                                  ("Intel(R) Arc(TM) A770 Graphics", 0x8086, True), ("Intel(R) Arc(TM) Graphics", 0x8086, False),
                                  ("Intel(R) Arc(TM) B580 Graphics", 0x8086, True)):
            self.assertEqual(hardware._is_discrete(name, vendor), own, name)

    def test_the_card_of_its_own_is_used(self):
        def card(i, name, vendor, gb):
            return hardware.Adapter(i, name, vendor, gb, "1.2.3.4", hardware._is_discrete(name, vendor))
        both = [card(0, "AMD Radeon(TM) Graphics", 0x1002, 6.0), card(1, "NVIDIA GeForce RTX 3050 Laptop GPU", 0x10DE, 4.0)]
        hardware.adapters.cache_clear()
        with (mock.patch.object(hardware, "_dxgi_adapters", lambda: both), mock.patch.object(hardware.os, "name", "nt"),
              mock.patch.dict(os.environ, {"MYDJ_GPU_WORKER": "1", "MYDJ_GPU": "1"}),
              mock.patch("onnxruntime.get_available_providers", lambda: ["DmlExecutionProvider"])):
            self.assertEqual(onnxrt._gpu_provider(), ("DmlExecutionProvider", {"device_id": "1"}))
        hardware.adapters.cache_clear()


class Decks(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "a")})
        self.env.start()
        self.songs = []
        for k in range(3):
            f = self.root / f"Song {k}.wav"
            sf.write(f, np.random.default_rng(k).normal(0, 0.1, (44100 * 5, 2)), 44100)
            fp = fingerprint(f.resolve())
            (cache_dir() / f"{fp}.json").write_text("{}", encoding="utf-8")
            shutil.copy(f, stems.stems_dir() / f"{fp}_vocals.flac")
            self.songs.append({"path": str(f)})

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def test_both_ways_with_progress(self):
        with mock.patch.object(deckfile.time, "monotonic", iter(range(10**6)).__next__):      # no throttle
            out, back = [], []
            r = deckfile.export_deck(self.root / "x", "Party", self.songs, on_progress=lambda *a: out.append(a))
            self.assertEqual((r["songs"], r["learned"]), (3, 3))
            os.environ["LOCALAPPDATA"] = str(self.root / "b")
            r = deckfile.import_deck(self.root / "x.mydjdeck", self.root / "music", lambda *a: back.append(a))
        self.assertEqual((len(r["songs"]), r["relearn"]), (3, 0))
        self.assertEqual(len(list(stems.stems_dir().iterdir())), 3)
        for seen in (out, back):
            done, total = [a[3] for a in seen], seen[0][4]
            self.assertEqual(done, sorted(done))
            self.assertEqual((seen[-1][0], done[-1]), (3, total))
            self.assertGreater(total, 5_000_000)
        self.assertEqual(back[0][3], 0)
        self.assertIn("learned", {a[5] for a in back[1:]})       # it moves while the stems are copied
        self.assertIn("songs", {a[5] for a in back})
        # A second import copies nothing and still ends at the full size.
        again = []
        deckfile.import_deck(self.root / "x.mydjdeck", self.root / "music", lambda *a: again.append(a))
        self.assertEqual(again[-1][3], again[-1][4])

    def test_no_room_is_said_before_anything_is_copied(self):
        deckfile.export_deck(self.root / "x", "Party", self.songs)
        os.environ["LOCALAPPDATA"] = str(self.root / "b")
        with mock.patch.object(deckfile.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=1 << 20)):
            with self.assertRaisesRegex(ValueError, "not enough space"):
                deckfile.import_deck(self.root / "x.mydjdeck", self.root / "music")
        self.assertEqual(list((self.root / "music").rglob("*.wav")), [])

    def test_damage_is_said_and_leaves_no_half_file(self):
        deckfile.export_deck(self.root / "x", "Party", self.songs)
        f = self.root / "x.mydjdeck"
        with zipfile.ZipFile(f) as z:
            at = z.getinfo("audio/002 Song 1.wav").header_offset + 5000
        raw = bytearray(f.read_bytes())
        raw[at:at + 100] = bytes(100)
        f.write_bytes(raw)
        os.environ["LOCALAPPDATA"] = str(self.root / "b")
        with self.assertRaisesRegex(ValueError, "damaged"):
            deckfile.import_deck(f, self.root / "music")
        self.assertEqual(list(self.root.rglob("*.part")), [])

    def test_a_file_cut_short_or_scrambled_anywhere(self):
        deckfile.export_deck(self.root / "x", "Party", self.songs)
        f = self.root / "x.mydjdeck"
        whole = f.read_bytes()
        rng = np.random.default_rng(3)
        for k in range(40):
            raw = bytearray(whole)
            if k % 4 == 0:
                raw = raw[:int(rng.integers(0, len(raw)))]
            else:            # the entries sit at the end, where a few bytes change what the zip says about itself
                lo = len(raw) - 3000 if k % 2 else 0
                for at in rng.integers(lo, len(raw), 12):
                    raw[at] = int(rng.integers(256))
            f.write_bytes(raw)
            os.environ["LOCALAPPDATA"] = str(self.root / f"b{k}")
            try:
                deckfile.import_deck(f, self.root / f"music{k}")
            except ValueError as e:
                self.assertRegex(str(e), "deck", str(e))
            self.assertEqual(list(self.root.rglob("*.part")), [])

    def test_a_disk_that_fills_up_or_goes_away(self):
        before = sorted(self.root.rglob("*"))
        for e, says in ((OSError(28, "No space left on device"), "filled up.*export the deck again"), (PermissionError(13, "denied", "x.mydjdeck.part"), "does not let"),
                        (OSError(21, "not ready", "E:/x.mydjdeck"), "still connected")):
            with mock.patch.object(deckfile.zipfile.ZipFile, "write", side_effect=e), self.assertRaisesRegex(ValueError, says):
                deckfile.export_deck(self.root / "x", "Party", self.songs)
            self.assertEqual(sorted(self.root.rglob("*")), before)
        with mock.patch.object(deckfile.Path, "replace", side_effect=PermissionError(13, "open elsewhere")), self.assertRaisesRegex(ValueError, "does not let"):
            deckfile.export_deck(self.root / "x", "Party", self.songs)
        self.assertEqual(sorted(self.root.rglob("*")), before)

    def test_stopped_by_the_user_leaves_no_half_file(self):
        before = sorted(self.root.rglob("*"))
        with self.assertRaises(deckfile.Cancelled):
            deckfile.export_deck(self.root / "x", "Party", self.songs, on_progress=lambda *a: deckfile.cancel())
        self.assertEqual(sorted(self.root.rglob("*")), before)
        deckfile.export_deck(self.root / "x", "Party", self.songs)          # the next one is not stopped
        os.environ["LOCALAPPDATA"] = str(self.root / "b")
        with self.assertRaises(deckfile.Cancelled):
            deckfile.import_deck(self.root / "x.mydjdeck", self.root / "music", lambda i, *a: i == 1 and deckfile.cancel())
        self.assertEqual(list(self.root.rglob("*.part")), [])
        self.assertEqual(len(deckfile.import_deck(self.root / "x.mydjdeck", self.root / "music")["songs"]), 3)


class Guesses(unittest.TestCase):
    def test_from_the_cache_only(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LOCALAPPDATA": d}):
            known, new = Path(d) / "Known.mp3", Path(d) / "New.mp3"
            known.write_bytes(b"a" * 100)
            new.write_bytes(b"b" * 100)
            fp = fingerprint(known.resolve())
            (stems.stems_dir() / f"{fp}_genre.json").write_text(json.dumps({"v": genre.GENRE_VERSION, "emb": [0.1] * 256}))
            with mock.patch("mydj.audio.load", side_effect=AssertionError("decoded a song")):
                got = genre.guesses([str(known), str(new), str(Path(d) / "gone.mp3")])
            self.assertEqual(list(got), [str(known)])
            self.assertIn(got[str(known)], genre.GENRES)


class Jump(unittest.TestCase):
    def test_a_jump_gets_its_audio_first(self):
        from types import SimpleNamespace as NS

        from mydj import serve

        made = []
        s = serve.Session.__new__(serve.Session)
        s.lock = threading.RLock()
        s.deck_files = {0: None}
        deck = lambda a, b: NS(g_start=a, t_last=b, loops=[], platters=[])  # noqa: E731
        s.mix = NS(decks=[deck(0, 200), deck(180, 400), deck(380, 600)])
        s.render_deck = made.append
        with mock.patch.object(serve, "background_priority"):
            s.prepare_at(2, 405.0)
            self.assertEqual(made, [2])
            s.prepare_at(1, 100.0)                     # only the song that is there already
            self.assertEqual(made, [2])
            with self.assertRaises(ValueError):
                s.prepare_at(3, 0.0)


if __name__ == "__main__":
    sys.exit(unittest.main())
