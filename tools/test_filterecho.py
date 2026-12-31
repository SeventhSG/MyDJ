"""Silent checks on Filter Echo and its switch."""
import os
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np

from mydj import filterecho
from mydj.judge import judge
from mydj.planner import TransitionPlan
from mydj.render import SR, _echo_tail


def plan(tech="filter_out"):
    return TransitionPlan(tech, 40, 8, 4, 1.0, 0.0, 2, 1.0, ["A's low end drains away and so on"])


class FilterEchoTest(unittest.TestCase):
    def test_on_by_default_and_independent(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"LOCALAPPDATA": d, "MYDJ_NEW_MOVES": "0"}):
            os.environ.pop("MYDJ_FILTER_ECHO", None)
            self.assertTrue(filterecho.on())
            filterecho.main(["off"])
            self.assertFalse(filterecho.on())
            filterecho.main(["on"])
            self.assertTrue(filterecho.on())

    def test_only_a_filter_out_into_a_strong_opening_and_not_too_often(self):
        t = lambda e: NS(fingerprint="x", bar_energy_db=np.array(e, float), bar_bass_db=np.array(e, float), downbeats=np.arange(20) * 2.0)
        strong, weak = t([-20.0] * 8 + [-2.0] * 12), t([-3.0] * 20)
        def go(p, tb, history=(), lines=()):
            with patch("mydj.ratings.pair_vote", return_value=0), patch("mydj.ratings.move_bias", return_value=0.0):
                filterecho.take_over(p, tb, tb, NS(lines=lines), list(history), "normal")
            return p.technique
        self.assertEqual(go(plan(), strong), "filter_echo")
        self.assertEqual(go(plan(), weak), "filter_out")
        self.assertEqual(go(plan("ease"), strong), "ease")
        self.assertEqual(go(plan(), strong, lines=[NS(start=15.0, end=17.0)]), "filter_out")   # mid word
        self.assertEqual(go(plan(), strong, history=[plan("filter_echo")] + [plan("blend")] * 3), "filter_out")
        self.assertEqual(go(plan(), strong, history=[plan("filter_echo")] + [plan("blend")] * 4), "filter_echo")

    def test_three_softer_echoes_then_nothing(self):
        y = np.random.default_rng(1).normal(0, 0.2, (2, 2 * SR)).astype(np.float32)
        at, e = _echo_tail(NS(echo=(2.0, 0.5, "three")), 0, y)
        self.assertEqual((at, e.shape[1]), (2 * SR, 3 * SR // 2))
        lv = [np.sqrt(np.mean(e[:, k * SR // 2:(k + 1) * SR // 2] ** 2)) for k in range(3)]
        self.assertTrue(lv[0] > 1.3 * lv[1] > 1.3 * 1.3 * lv[2] > 0)
        self.assertLess(np.abs(e[:, -4:]).max(), 0.01)

    def test_the_judge_accepts_the_silence_for_this_move_only(self):
        n = np.random.default_rng(2).normal(0, 0.1, (2, 40 * SR)).astype(np.float32)
        a, b = n.copy(), n.copy()
        a[:, 12 * SR:] = 0
        b[:, :14 * SR] = 0
        score = lambda tech: judge(a, b, 0.0, 10.0, 14.0, tech=tech, t_drop=14.0)["score"]
        self.assertGreater(score("filter_echo"), 90)
        self.assertLess(score("filter_out"), 60)


if __name__ == "__main__":
    unittest.main()
