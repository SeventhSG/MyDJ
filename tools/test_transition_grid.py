"""Silent checks on transition envelopes and both decks' time maps."""
import unittest
from types import SimpleNamespace

from mydj.livemix import PRE, attach
from mydj.planner import TransitionPlan
from mydj.render import Deck
from test_livemix_bass_swap import track


class TransitionGridTest(unittest.TestCase):
    def setUp(self):
        self.a = track("A", 2, [-4] * 32)
        self.b = track("B", 2, [-4] * 32)
        self.vox = SimpleNamespace(lines=[], phrases=[], breaks=[], bar_activity=[])

    def build(self, technique, bars):
        deck = Deck(self.a, 0, self.a.duration, anchors=[(0, 0), (12, 12), (14, 14.02), (16, 16)])
        plan = TransitionPlan(technique, 8, 4, bars, 1, 0, 0, 0, [], extra={"under": True})
        incoming, start, end = attach(deck, self.b, plan, self.vox, self.vox, 1, 1, (8, 40), {})
        return deck, incoming, start, end

    def test_gate_tracks_both_bar_lines(self):
        for bars in (1, 2):
            with self.subTest(bars=bars):
                a, b, start, end = self.build("gate_chop", bars)
                self.assertAlmostEqual(start, float(a.to_global(16 - 2 * bars)))
                self.assertAlmostEqual(end, 16)
                for k in range(bars + 1):
                    self.assertAlmostEqual(float(b.to_global(8 - 2*k)), float(a.to_global(16 - 2*k)))
                self.assertAlmostEqual(float(b.to_global(10)), 18)
                for k in range(bars):
                    self.assertAlmostEqual(a.env["gain"][1 + k*32][0], float(a.to_global(16 - 2*(bars-k))))
                self.assertTrue(all(x[0] < y[0] and x[1] < y[1] for x, y in zip(b.anchors, b.anchors[1:])))

    def test_roll_has_no_incoming_bar_under_it(self):
        for bars in (1, 2):
            with self.subTest(bars=bars):
                a, b, start, end = self.build("roll_drop", bars)
                self.assertAlmostEqual(b.in_start, self.b.downbeats[4] - PRE)
                self.assertAlmostEqual(end, float(b.to_global(self.b.downbeats[4])))
                self.assertEqual(len(a.loops), bars)
                self.assertAlmostEqual(end - start, 2 + (bars - 1) * 1.98)
                self.assertFalse(b.env.get("gain"))
