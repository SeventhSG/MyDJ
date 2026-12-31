"""Silent checks: the bass is back on the drop after every kind of build-up."""
import unittest

import numpy as np

from mydj import remix


class Deck:
    def __init__(self, low):
        self.env = {"low": sorted(low)}

    def add_env(self, name, points):
        self.env[name].extend(points)
        self.env[name].sort()


def low(d, t):
    return float(np.interp(t, *zip(*d.env["low"])))


class Slam(unittest.TestCase):
    DIP = [(96.0, 1.0), (96.5, 0.0), (100.0 - remix.EPS, 0.0)]

    def test_bass_returns_after_a_dip(self):
        d = Deck(self.DIP)
        remix._slam(d, 100.0, 2.0)
        self.assertEqual(low(d, 99.9), 0.0)
        self.assertAlmostEqual(low(d, 100.0), remix.SLAM)
        self.assertAlmostEqual(low(d, 104.0), 1.0)
        self.assertAlmostEqual(low(d, 200.0), 1.0)

    def test_bass_returns_even_when_a_transition_is_close(self):
        d = Deck(self.DIP + [(105.0, 1.0), (107.0, 0.0)])
        remix._slam(d, 100.0, 2.0)
        self.assertAlmostEqual(low(d, 100.0), 1.0)
        self.assertAlmostEqual(low(d, 105.0), 1.0)
        self.assertAlmostEqual(low(d, 107.0), 0.0)

    def test_no_dip_and_a_transition_close_changes_nothing(self):
        d = Deck([(105.0, 1.0), (107.0, 0.0)])
        remix._slam(d, 100.0, 2.0)
        self.assertEqual(d.env["low"], [(105.0, 1.0), (107.0, 0.0)])


if __name__ == "__main__":
    unittest.main()
