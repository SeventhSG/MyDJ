"""Silent checks on loops into a drop: B's voice on the one, an even roll, no silence between songs that match."""
import unittest
from types import SimpleNamespace as NS

import numpy as np

from mydj import livemix, movequality, render
from mydj.audio import SR
from mydj.compat import Match


def match(grade, gap=0.0, genre=0):
    return Match(grade, gap, 1.0, "adjacent", 1, genre)


def deck(vox):
    return NS(env={"vox": list(vox)}, to_global=lambda t: np.asarray(t, float) + 100.0, to_track=lambda g: np.asarray(g, float) - 100.0,
              ta=NS(beats=np.arange(60) * 0.5, downbeats=np.arange(15) * 2.0))


class Loops(unittest.TestCase):
    def land(self, tech, vox):
        bd = deck(vox)
        p = NS(technique=tech, b_start_bar=4, a_vox_end=None, extra={"drop": 4, "t_drop": 108.0})
        before = livemix.voice_wait(bd, NS(beat_activity=[1.0] * 60), p)
        livemix._voice_lands(None, bd, bd.ta, p)
        return before, livemix.voice_wait(bd, NS(beat_activity=[1.0] * 60), p), bd.env["vox"]

    def test_the_voice_opens_on_the_drop(self):
        before, after, env = self.land("roll_drop", [(110.18, 0.0), (110.2, 1.0)])
        self.assertAlmostEqual(before, 2.2, delta=0.1)
        self.assertLess(after, 0.06)
        self.assertEqual(env[-1], (108.0, 1.0))

    def test_an_open_voice_and_a_blend_are_left_alone(self):
        for tech, vox in (("roll_drop", [(107.0, 0.0), (107.02, 1.0)]), ("blend", [(110.0, 0.0), (110.02, 1.0)])):
            self.assertEqual(self.land(tech, vox)[2], vox)

    def test_repeats_join_without_a_hole(self):
        sr = render.SR
        x = np.tile(0.2 * np.sin(2 * np.pi * 220 * np.arange(8 * sr) / sr).astype(np.float32), (2, 1))
        y = render._render_loop(render.Loop(2.0, 4.0, "inst", 0.0, [1.0, 1.0, 0.5, 0.5], 2.0), x, None)[1][0]
        lv = [np.sqrt(np.mean(y[int(t * sr) - 60:int(t * sr) + 60] ** 2)) for t in (1.0, 2.0, 2.5)]
        self.assertGreater(min(lv), 0.05)
        self.assertLess(np.abs(np.diff(y)).max(), 0.05)

    def test_silence_only_between_songs_that_do_not_fit(self):
        self.assertFalse(livemix.filterecho_fits(match("perfect")))
        self.assertFalse(livemix.filterecho_fits(match("good", 0.05, 1)))
        self.assertTrue(livemix.filterecho_fits(match("poor", 0.12)))
        self.assertTrue(livemix.filterecho_fits(match("good", 0.0, 2)))

    def test_the_judge_hears_them(self):
        clean = {"score": 100, "grade": "A", "verdict": "clean", "notes": []}
        def score(tech, **x):
            return movequality.judge_plan(clean, NS(technique=tech, key_distance=0, stretch_pct=0, tempo_ratio=1, score=5, extra=x))["score"]
        self.assertEqual(score("roll_drop", voice_wait=0.1, rolls=[[0.5, 0.5], [0.25, 0.25, 0.125]]), 100)
        self.assertLess(score("roll_drop", voice_wait=2.2), 70)
        self.assertLess(score("roll_drop", rolls=[[1.0, 0.25, 0.25]]), 100)
        self.assertLess(score("filter_echo", fit="good"), 65)
        self.assertEqual(score("filter_echo", fit="good", switch=["Chill", "Dance"]), 100 - 12)


class SolidBar(unittest.TestCase):
    """A looped bar with a stop in it cuts out on every pass (La Feve into Mamacita, 2026-12-31)."""

    def song(self, stops):
        n = 2 * SR
        x = np.random.default_rng(1).normal(0, 0.1, (2, 8 * n)).astype(np.float32)
        for bar in stops:
            x[:, (bar + 1) * n - int(0.18 * SR):(bar + 1) * n] = 0.0
        return x, n

    def test_a_bar_that_stops_is_not_looped(self):
        x, n = self.song([5, 4])
        self.assertEqual(render._solid_bar(x, 5 * n, 6 * n), (3 * n, 4 * n))

    def test_a_solid_bar_stays_and_so_does_one_without_a_better(self):
        x, n = self.song([])
        self.assertEqual(render._solid_bar(x, 5 * n, 6 * n), (5 * n, 6 * n))
        x, n = self.song(range(8))
        self.assertEqual(render._solid_bar(x, 5 * n, 6 * n), (5 * n, 6 * n))


if __name__ == "__main__":
    unittest.main()
