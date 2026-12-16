"""Deck wave, grid and key confidence checks, without audio devices or real songs."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from mydj import finewave
from mydj.keys import camelot, camelot_distance, harmonic_confidence


class HarmonicConfidenceTest(unittest.TestCase):
    def test_relative_key_runner_up_is_not_doubt(self):
        scores = np.zeros(24)
        scores[0] = 0.50      # C major
        scores[12 + 9] = 0.49  # A minor: relative, same Camelot number
        scores[2] = 0.30      # D major: two steps away, would clash
        self.assertAlmostEqual(harmonic_confidence(scores, 0), 0.20)

    def test_clashing_runner_up_is_doubt(self):
        scores = np.zeros(24)
        scores[0], scores[6] = 0.50, 0.49   # C major vs F# major: opposite sides of the wheel
        self.assertAlmostEqual(harmonic_confidence(scores, 0), 0.01)

    def test_rivals_are_two_or_more_steps_away(self):
        for best in range(24):
            for i in range(24):
                a = camelot(best % 12, "major" if best < 12 else "minor")
                b = camelot(i % 12, "major" if i < 12 else "minor")
                scores = np.zeros(24)
                scores[best], scores[i] = 1.0, 0.9 if i != best else 1.0
                if i != best and camelot_distance(a, b) >= 2:
                    self.assertAlmostEqual(harmonic_confidence(scores, best), 0.1, places=6)


class FineWaveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.song = Path(self.tmp.name) / "song.mp3"
        self.song.write_bytes(b"x" * 4096)
        finewave._mem.clear(); finewave._paths.clear(); finewave._failed.clear(); finewave._pending.clear()
        self.cache = patch("mydj.finewave.cache_dir", return_value=Path(self.tmp.name))
        self.cache.start()

    def tearDown(self):
        self.cache.stop()
        self.tmp.cleanup()

    def test_for_deck_maps_and_rounds(self):
        arr = np.array([[t, 0.12345, 0.456, 0.333, 0.211] for t in np.arange(0, 10, 0.5)], dtype=np.float32)
        np.save(finewave._path_for(str(self.song)), arr)
        rows = finewave.for_deck(str(self.song), 2.0, 4.0, lambda ts: [t + 100 for t in ts])
        self.assertEqual([r[0] for r in rows], [102.0, 102.5, 103.0, 103.5, 104.0])
        self.assertEqual(rows[0][1:], [0.123, 0.46, 0.33, 0.21])

    def test_fingerprint_read_once(self):
        with patch("mydj.finewave.fingerprint", return_value="f" * 32) as fp:
            for _ in range(5):
                finewave._path_for(str(self.song))
        self.assertEqual(fp.call_count, 1)

    def test_broken_file_stops_retrying(self):
        submitted = []
        # The pool runs the job on another thread after get() returns; do the same here, in order.
        with patch.object(finewave._pool, "submit", side_effect=lambda fn, *a: submitted.append((fn, a))), \
                patch("librosa.load", side_effect=ValueError("not audio")):
            for _ in range(6):
                self.assertIsNone(finewave.get(str(self.song)))
                while submitted and not getattr(self, "_ran", 0) == len(submitted):
                    fn, a = submitted[-1]
                    fn(*a)
                    self._ran = len(submitted)
        self.assertEqual(len(submitted), finewave.MAX_TRIES)

    def test_old_versions_swept(self):
        old = Path(self.tmp.name) / ("a" * 32 + ".wave2.npy")
        old.write_bytes(b"0")
        finewave._swept = False
        finewave._path_for(str(self.song))
        self.assertFalse(old.exists())


class BarLengthTest(unittest.TestCase):
    def test_odd_first_bar_does_not_set_the_bar_length(self):
        from mydj.serve import deck_shape
        bars = [0.0, 1.73] + [1.73 + 3.04 * i for i in range(1, 12)]
        ta = SimpleNamespace(downbeats=bars, beats=bars, bpm=79.0, sections=[], bar_energy_db=[-3.0] * 13,
                             bar_bass_db=[-3.0] * 13, bar_harmonic_db=[-3.0] * 13, title="t", path="p")
        d = SimpleNamespace(ta=ta, in_start=0.0, in_end=40.0, g_start=0.0,
                            to_global=lambda x: np.asarray(x, dtype=float) if not np.isscalar(x) else float(x))
        shape = deck_shape(d, None)
        self.assertAlmostEqual(shape["bar_s"], 3.04, places=2)


if __name__ == "__main__":
    unittest.main()
