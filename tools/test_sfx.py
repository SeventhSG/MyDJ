"""Silent soundboard tests. Decode to temporary files only."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from mydj import sfx


class PadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "sounds"
        self.folder.mkdir()
        (self.folder / ".made").touch()
        self.enterContext(patch.object(sfx, "sounds_dir", return_value=self.folder))
        self.pack = sfx.PACK
        self.enterContext(patch.object(sfx, "PACK", self.root / "none"))

    def decode(self, name, data):
        sf.write(self.folder / name, data, sfx.RATE)
        result = sfx.decode(name, self.root)
        return np.fromfile(result["path"], dtype=np.float32).reshape(-1, 2)

    def test_sustained_level_and_tail(self):
        tone = np.sin(np.arange(sfx.RATE) * (2 * np.pi * 440 / sfx.RATE))
        for name, ceiling in (("Siren.wav", sfx.MAX_RMS), ("Whistle.wav", 0.12)):
            y = self.decode(name, np.pad(tone, (sfx.RATE, sfx.RATE)))
            self.assertTrue(sfx.RATE <= len(y) <= sfx.RATE * 1.16)
            self.assertLessEqual(np.sqrt(np.mean(y[1000:5410] ** 2)), ceiling + 1e-4)
            self.assertAlmostEqual(float(y[-1, 0]), 0)

    def test_transient_and_pad_order(self):
        y = self.decode("Hand clap.wav", np.pad([0.85], (1000, 10000)))
        self.assertAlmostEqual(float(np.abs(y).max()), sfx.PEAK, places=5)
        for name in ("Air horn.mp3", "MyDJ boom.wav", "Extra.wav", "credits.txt"):
            (self.folder / name).touch()
        pads = sfx.board()["sounds"]
        self.assertEqual([p["name"] for p in pads], ["Air horn", "Hand clap", "Extra", "MyDJ boom"])
        self.assertEqual(pads[1]["kind"], "percussion")

    def test_where_a_sound_is_over(self):
        # A riser that climbs for 3 s and rings out for 1: it belongs on the beat where the climb ends.
        n = 3 * sfx.RATE
        climb = np.random.default_rng(1).uniform(-1, 1, n) * np.linspace(0, 1, n)
        sf.write(self.folder / "Riser.wav", np.concatenate([climb, climb[-1] * np.exp(-np.arange(sfx.RATE) / 2000)]), sfx.RATE)
        self.assertAlmostEqual(sfx.decode("Riser.wav", self.root)["end"], 3.0, delta=0.05 + 0.03)   # 1 percent of silence in front goes
        # The ones the midnight show may pick, against their own sound: loud up to there, quieter after.
        with patch.object(sfx, "PACK", self.pack):
            (self.folder / ".made").unlink()
            sfx.board()
            for name in ("Noise riser.mp3", "Rising siren.mp3", "Reverse cymbal.mp3"):
                r = sfx.decode(name, self.root)
                y = np.fromfile(r["path"], dtype=np.float32).reshape(-1, 2)
                k, w = int(r["end"] * sfx.RATE), sfx.RATE // 20
                rms = lambda z: float(np.sqrt(np.mean(z ** 2))) if len(z) else 0.0
                top = max(rms(y[i:i + w]) for i in range(0, len(y) - w, w // 4))
                self.assertGreater(rms(y[k - w:k]), 0.45 * top, name)
                self.assertLess(rms(y[k:k + w]), 0.5 * top, name)
                print(f"{name}: {len(y) / sfx.RATE:.2f} s long, over at {r['end']:.2f} s")

    def test_silence_and_outside_files(self):
        with self.assertRaisesRegex(RuntimeError, "silent"):
            self.decode("empty.wav", np.zeros(sfx.RATE))
        (self.root / "outside.wav").touch()
        for name in ("../outside.wav", str(self.root / "outside.wav"), ".made", "missing.wav"):
            with self.assertRaises(ValueError):
                sfx.decode(name, self.root)

    def test_shipped_sounds_arrive_once(self):
        shipped = [f for f in self.pack.iterdir() if f.suffix.lower() in sfx.EXTS]
        self.assertEqual(len(shipped), 26)
        credits = (self.pack / "MyDJ sounds credits.txt").read_text(encoding="utf-8")
        (self.folder / ".made").unlink()
        (self.folder / "air horn.MP3").write_bytes(b"mine")
        with patch.object(sfx, "PACK", self.pack):
            pads = sfx.board()["sounds"]
            self.assertEqual(len(pads), 29)                       # with the three MyDJ makes
            for f in shipped:
                self.assertIn(f"{f.stem} | ", credits)
                self.assertNotEqual(sfx._kind(f.stem), "other", f.name)
            self.assertEqual((self.folder / "air horn.MP3").read_bytes(), b"mine")
            for f in shipped:
                if f.stem != "Air horn":
                    self.assertGreater(sfx.decode(f.name, self.root)["seconds"], 0.05)
            (self.folder / "Laser.mp3").unlink()
            self.assertNotIn("Laser", [p["name"] for p in sfx.board()["sounds"]])


if __name__ == "__main__":
    unittest.main()
