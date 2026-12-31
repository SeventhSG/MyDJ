"""Rules for pairs that do not fit (2026-12-31): which moves they may not get."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mydj.compat import Match  # noqa: E402
from mydj.livemix import unfit  # noqa: E402
from mydj.movequality import judge_plan  # noqa: E402


def plan(tech, bars=4, stretch=0.0, **extra):
    return NS(technique=tech, length_bars=bars, stretch_pct=stretch, extra=extra, key_distance=5, tempo_ratio=1.0, score=0)


WIDE = Match("poor", 0.096, 1.0, "diagonal", 2, 0)
CLASH = Match("poor", 0.051, 1.0, "clash", 5, 0)
KEY_ONLY = Match("poor", 0.02, 1.0, "clash", 5, 0)
GOOD = Match("good", 0.05, 1.0, "same", 0, 0)


class UnfitTest(unittest.TestCase):
    def test_the_two_moves_he_marked_down(self):
        self.assertTrue(unfit(plan("bend", 2, 7.9), WIDE))
        self.assertTrue(unfit(plan("drums_in"), CLASH))

    def test_clean_handovers_stay(self):
        for t in ("ease", "filter_out", "filter_echo", "roll_drop", "vocal_throw", "acapella_drop", "echo_cut", "cut", "fade"):
            self.assertFalse(unfit(plan(t), CLASH), t)
        self.assertFalse(unfit(plan("bend", 2, 5.0), WIDE))

    def test_short_eq_swap_and_ride_stay(self):
        self.assertFalse(unfit(plan("blend", 4), KEY_ONLY))
        self.assertTrue(unfit(plan("blend", 8), KEY_ONLY))
        self.assertFalse(unfit(plan("ride", 8, ride=1.06), WIDE))

    def test_a_pair_that_fits_is_untouched(self):
        for t in ("bend", "drums_in", "blend", "mashup"):
            self.assertFalse(unfit(plan(t, 8, 9.0), GOOD), t)

    def test_the_judge_marks_drums_under_a_key_clash(self):
        v = judge_plan({"score": 95, "grade": "A", "verdict": "", "notes": []}, plan("drums_in", fit="poor"))
        self.assertLess(v["score"], 80)


if __name__ == "__main__":
    unittest.main()
