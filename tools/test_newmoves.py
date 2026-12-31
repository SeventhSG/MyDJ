"""Silent checks on the new mixing rules (newmoves) and their switch."""
import os
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np

from mydj import newmoves
from mydj.livemix import attach
from mydj.planner import TransitionPlan
from mydj.render import Deck
from test_livemix_bass_swap import track

FIT = dict(grade="good", key_rel="same", tempo_gap=0.01, tempo_k=1.0)
HAVE = [(4, ("blend", "mashup", "filter_swap", "drums_in", "trade", "drum_bridge"))]


class SwitchTest(unittest.TestCase):
    def test_on_by_default_and_the_environment_wins(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"LOCALAPPDATA": d}):
            os.environ.pop("MYDJ_NEW_MOVES", None)
            self.assertTrue(newmoves.on())
            os.environ["MYDJ_NEW_MOVES"] = "0"
            self.assertFalse(newmoves.on())
            os.environ.pop("MYDJ_NEW_MOVES")
            newmoves.main(["off"])
            self.assertFalse(newmoves.on())
            os.environ["MYDJ_NEW_MOVES"] = "1"
            self.assertTrue(newmoves.on())
            os.environ.pop("MYDJ_NEW_MOVES")
            newmoves.main(["on"])
            self.assertTrue(newmoves.on())


class RulesTest(unittest.TestCase):
    def test_slow_songs_get_a_phrase_but_not_a_longer_one(self):
        at = lambda bpm, **k: newmoves.lengths(HAVE, NS(**{**FIT, **k}), "rap", "folk", False, 240 / bpm)
        self.assertEqual(at(89), [(8, ("blend", "filter_swap", "bass_swap"))])
        self.assertEqual(at(80), [])
        self.assertEqual(at(89, grade="poor", tempo_gap=0.06), [])                    # only the tempo is off
        self.assertEqual(at(89, key_rel="clash"), [])
        self.assertEqual(newmoves.lengths(HAVE, NS(**FIT), "rap", "chill", False, 2.0), [])
        self.assertEqual(newmoves.lengths(HAVE, NS(**FIT), "rap", "folk", True, 2.0), [])

    def test_bass_out_needs_bass_in_b_and_takes_turns(self):
        full, late = track("F", 2.0, [-3.0] * 32), track("L", 2.0, [-20.0] * 8 + [-3.0] * 24)
        self.assertTrue(newmoves.bass_out([], full, 0, 8, None))
        self.assertFalse(newmoves.bass_out([], late, 0, 8, None))
        self.assertFalse(newmoves.bass_out([NS(technique="blend", extra={"bass": "out"})], full, 0, 8, None))
        self.assertFalse(newmoves.bass_out([], full, 0, 8, np.full(32, -15.0)))

    def test_a_voice_that_sings_through_the_drop_comes_in_with_it(self):
        b = track("B", 2.0, [-4.0] * 32)
        n = len(b.beats)
        p = lambda: TransitionPlan("blend", 8, 0, 4, 1, 0, 0, 0, [], extra={"drop": 4})
        sings = lambda breaks, act=1.0: NS(lines=[NS(start=0.0, end=60.0)], phrases=[], breaks=breaks, beat_activity=np.full(n, act))
        inc = Deck(b, 0, b.duration, anchors=[(0, 16), (64, 80)])             # B's drop, bar 4, is at 24 s
        at = lambda vm, a_end=17.0, b_from=26.0: newmoves.voice_at(inc, vm, 4, a_end, b_from, p())
        self.assertEqual(at(sings([])), 24.0)                                 # no breath: on the drop
        self.assertEqual(at(sings([3.0, 7.0, 9.0])), 23.0)                    # a breath before it: a lead-in
        self.assertIsNone(at(sings([], 0.1)))                                 # nobody sings there
        self.assertIsNone(at(sings([]), a_end=25.0))                          # A still sings
        self.assertEqual(inc.env["vox"], [])

    def test_touch_never_repeats(self):
        last = None
        for i in range(30):
            p = NS(technique="blend", length_bars=8, b_start_bar=0,
                   extra={"drop": 8})
            t = newmoves.pick_touch(p, [NS(extra={"touch": last})] if last else [], f"x{i}")
            self.assertNotEqual(t, last)
            last = t

    def test_nothing_thins_out_over_a_breath(self):
        floor = np.array([-7.0] * 7 + [-20.0] + [-7.0] * 24)       # B stops for a beat before its drop
        full = track("F", 2.0, [-3.0] * 32)
        self.assertFalse(newmoves.bass_out([], full, 0, 8, None, floor))
        self.assertTrue(newmoves.bass_out([], full, 8, 16, None, floor))
        p = NS(technique="blend", length_bars=8, b_start_bar=0, extra={"drop": 8})
        self.assertNotIn("thin", {newmoves.pick_touch(p, [], f"x{i}", floor) for i in range(30)})


class TimelineTest(unittest.TestCase):
    def test_one_bassline_at_a_time_and_no_hole(self):
        vox = NS(lines=[], phrases=[], breaks=[], bar_activity=[])
        ev = lambda pts, t: np.interp(t, [q[0] for q in pts], [q[1] for q in pts]) if pts else np.ones_like(t)
        for bars in (4, 8):
            for touch in newmoves.TOUCHES:
                for kd in (0, 5):
                    with self.subTest(bars=bars, touch=touch, kd=kd):
                        a, b = track("A", 2.0, [-4.0] * 32), track("B", 2.0, [-4.0] * 32)
                        deck = Deck(a, 0, a.duration, anchors=[(0, 0), (64, 64)])
                        deck.add_env("mid", [(1.0, 0.5), (3.0, 1.0)])          # left by the handover before
                        p = TransitionPlan("blend", 8, 0, bars, 1, 0, kd, 0, [],
                                           extra={"drop": bars, "bass": "out", "touch": touch})
                        inc, g0, g1 = attach(deck, b, p, vox, vox, 1, 1, (20, 40), {})
                        self.assertEqual((g0, g1), (16.0, 16.0 + 2 * bars))
                        self.assertEqual(p.extra["t_bass_swap"], g0)
                        self.assertEqual(deck.env["mid"][:2], [(1.0, 0.5), (3.0, 1.0)])
                        for e in (*deck.env.values(), *inc.env.values()):
                            self.assertEqual(e, sorted(e))
                        t = np.linspace(g0 + 0.6, g1, 200)
                        ga, gb = ev(deck.env["gain"], t), ev(inc.env["gain"], t)
                        self.assertLess(float(np.max(ga * ev(deck.env["low"], t))), 0.01)
                        self.assertGreater(float(np.min(gb * ev(inc.env["low"], t))), 0.6)
                        self.assertGreater(float(np.min(ga[t < g1 - 0.3])), 0.99)      # A holds to the bar line


if __name__ == "__main__":
    unittest.main()
