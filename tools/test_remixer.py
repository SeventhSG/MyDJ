"""Remix: two made-up songs become one track in time, the limits hold, and files stay where they belong.

Run: python tools/test_remixer.py (makes no sound)"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from mydj import remixer as R  # noqa: E402
from mydj.keys import camelot  # noqa: E402

SR = R.SR


def song(bpm, key=0, bars=48, sung=True, drift=0.0, name="a"):
    """A context with just what remixer reads: even (or drifting) beats and a hook at bar 16."""
    step = 60 / bpm * (1 + drift * np.sin(np.arange(bars * 4) / 9))
    beats = np.concatenate([[0.4], 0.4 + np.cumsum(step)])
    ta = NS(path=f"{name}.wav", title=name, fingerprint=name, bpm=float(bpm), beats=beats.tolist(), downbeats=beats[::4].tolist(),
            n_bars=bars, key_pc=key, key_mode="major", camelot=camelot(key, "major"), key_confidence=1.0, beat_stability=0.01, lufs=-14.0,
            bar_energy_db=[-12.0] * 8 + [-6.0] * 8 + [0.0] * 16 + [-6.0] * (bars - 32), sections=[],
            bar_beat_index=lambda b: 4 * b)
    act = [0.0] * 4 + [0.9 if sung else 0.0] * (bars - 4)
    return NS(ta=ta, vm=NS(bar_activity=act, lines=[], words=[]), hooks=[NS(start_bar=16, end_bar=32, repeats=[], score=1.0)])


def clicks(ta, every=1):
    x = np.zeros((2, int((ta.beats[-1] + 2) * SR)), np.float32)
    for b in ta.beats[::every]:
        i = int(b * SR)
        x[:, i:i + 200] += np.hanning(200).astype(np.float32) * 0.5
    return x


class Ranking(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("mydj.levels.inst_bars", lambda ta: None))

    def test_order(self):
        cs = [song(120, 0, name="a"), song(121, 0, name="b"), song(132, 6, name="c")]
        got = R.rank(cs)
        self.assertEqual({got[0].voice, got[0].beat}, {0, 1})
        self.assertTrue(all(0 <= f.score <= 100 and abs(f.shift) <= R.MAX_SHIFT for f in got))

    def test_refuses(self):
        self.assertIsNone(R.best_fit([song(100), song(128, name="b")], 0, 1))
        self.assertIsNone(R.best_fit([song(120, sung=False), song(120, sung=False, name="b")], 0, 1))
        one = song(120)
        self.assertEqual(R.rank([one, one]), [])

    def test_two_copies_of_a_song(self):
        T = lambda t: NS(title=t, fingerprint=t)
        for a, b in (("69 - Justin Bieber - Beauty And A Beat", "Justin Bieber - Beauty And A Beat (Official Music Video) ft. Nicki Minaj"),
                     ("Hey Baby (Drop It to the Floor)", "Hey Baby (Drop It to the Floor)_1"), ("INNA - Love (Official Music Video)", "Love")):
            self.assertTrue(R.same_song(T(a), T(b)), (a, b))
        for a, b in (("INNA - Love", "Love Story"), ("Rain Over Me", "Rain"), ("911", "99"), ("Artist - A", "Artist - B")):
            self.assertFalse(R.same_song(T(a), T(b)), (a, b))
        self.assertEqual(R._clean("69 - Justin Bieber - Beauty (Official Video)"), "Justin Bieber - Beauty")

    def test_half_time(self):
        self.assertIsNotNone(R.best_fit([song(75), song(150, name="b")], 0, 1))

    def test_plan_is_whole(self):
        cs = [song(120), song(122, name="b")]
        for length in ("full", "short"):
            for v in range(4):
                ps = R.plan(*cs, R.fit(cs, 0, 1), length, v)
                self.assertEqual([p.start for p in ps], list(np.cumsum([0] + [p.bars for p in ps[:-1]])))
                self.assertIn("hook", [p.name for p in ps])
                self.assertTrue(all(0 <= p.beat_bar and p.beat_bar + p.bars <= 48 for p in ps))


class Timing(unittest.TestCase):
    def test_grid(self):
        """Every click of a drifting song lands on the grid within 12 ms."""
        for bpm, drift, k, T in ((100, 0.02, 1.0, 0.58), (128, 0.0, 1.0, 60 / 128), (75, 0.01, 2.0, 0.4)):
            c = song(bpm, drift=drift)
            y = R.lay(clicks(c.ta), c.ta, 8, 32, k, T, before=4)[0]
            for g in np.arange(0, 32, k):
                i = int(round((4 + g) * T * SR))
                seg = np.abs(y[max(0, i - 2000):i + 2200])
                at = (np.argmax(seg) + max(0, i - 2000) - i - 100) / SR
                self.assertLess(abs(at), 0.012, (bpm, drift, k, g))


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp)}))

    def put(self, n, made=0):
        ident = f"{n:032x}"
        d = R.root() / ident
        d.mkdir(parents=True)
        sf.write(d / "mix.wav", np.zeros((SR, 2)), SR)
        (d / "info.json").write_text(json.dumps({"id": ident, "title": "A x B", "made": made, "saved": ""}), encoding="utf-8")
        return ident


class Files(Folder):
    def test_ids(self):
        (self.tmp / "music").mkdir()
        for bad in ("", None, "..", "../../music", "a" * 31, "A" * 32, 5):
            for call in (R.drop, R.samples, R.save):
                with self.assertRaises(ValueError):
                    call(bad)
        self.assertTrue((self.tmp / "music").is_dir())

    def test_keeps_the_newest(self):
        ids = [self.put(n, n) for n in range(R.KEEP + 3)]
        (R.root() / "my notes").mkdir()
        R._sweep(ids[-1])
        self.assertEqual([i["id"] for i in R.listing()], ids[:2:-1])
        self.assertTrue((R.root() / "my notes").is_dir())

    def test_save(self):
        ident = self.put(1)
        for ext in (".mp3", ".flac", ".wav", ".m4a"):
            out = self.tmp / f"mix{ext}"
            self.assertEqual(R.save(ident, "x", str(out))["file"], str(out))
            self.assertGreater(out.stat().st_size, 500)
        self.assertEqual(R.listing()[0]["saved"], str(out))
        with self.assertRaises(ValueError):
            R.save(ident, "x", str(self.tmp / "nowhere" / "a.mp3"))
        self.assertFalse(list(self.tmp.glob(".*")))

    def test_one_at_a_time(self):
        with R._one_job("make") as stop:
            with self.assertRaises(ValueError), R._one_job("make"):
                pass
            R.cancel()
            self.assertTrue(stop.is_set())
        with R._one_job("make"):
            pass


class Whole(Folder):
    def session(self):
        cs = {"a.wav": song(120), "b.wav": song(124, 2, name="b")}
        self.events = []
        return NS(ctx=cs, out=NS(event=lambda name, **d: self.events.append((name, d))))

    def make(self, s, **kw):
        def voice(path, x=None):
            ta = s.ctx[path].ta
            t = np.arange(int((ta.beats[-1] + 2) * SR)) / SR
            return np.stack([0.15 * np.sin(2 * np.pi * 330 * t)] * 2).astype(np.float32)
        with patch("mydj.levels.inst_bars", lambda ta: None), patch("mydj.audio.load", lambda p: clicks(s.ctx[p].ta) + voice(p)), \
                patch("mydj.stems.separate_vocals", voice), patch("mydj.stems.separate_drums", lambda p: clicks(s.ctx[p].ta)), \
                patch("mydj.serve.background_priority", lambda: None), patch("mydj.remixer.Path.is_file", return_value=True):
            return R.make(s, "a.wav", "b.wav", **kw)

    def test_make(self):
        s = self.session()
        r = self.make(s, length="short")
        x, sr = sf.read(R.samples(r["id"])[0])
        self.assertEqual(sr, SR)
        self.assertTrue(np.isfinite(x).all())
        self.assertLessEqual(np.abs(x).max(), 1.0)
        self.assertAlmostEqual(len(x) / SR, r["duration"], delta=0.02)
        done = [d["done"] for n, d in self.events if d["stage"] == "mix"]
        self.assertEqual(done, sorted(done))
        self.assertEqual(R.listing()[0]["id"], r["id"])

    def test_missing_song(self):
        s = self.session()
        with patch.object(R.Path, "is_file", lambda p: False), self.assertRaisesRegex(ValueError, "not there any more"):
            R.make(s, "a.wav", "b.wav")
        self.assertFalse(list(R.root().iterdir()) if R.root().is_dir() else [])

    def test_cancel_leaves_nothing(self):
        s = self.session()
        s.out.event = lambda name, **d: R.cancel() if d.get("done", 0) > 0.3 else None
        self.assertEqual(self.make(s), {"cancelled": True})
        self.assertEqual(list(R.root().iterdir()), [])


if __name__ == "__main__":
    unittest.main()
