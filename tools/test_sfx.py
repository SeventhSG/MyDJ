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
