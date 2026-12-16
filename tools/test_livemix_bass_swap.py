"""Verify bass-swap selection and timing without opening an audio device."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mydj.analysis import TrackAnalysis
from mydj.livemix import _low_end_entry, attach
from mydj.planner import TransitionPlan
from mydj.render import Deck, Mix, Transition
from mydj.serve import timeline


def track(name: str, bar_seconds: float, bass: list[float]) -> TrackAnalysis:
    bars = len(bass)
    return TrackAnalysis(
        path=f"{name}.wav", fingerprint=name, title=name, duration=bars * bar_seconds,
        bpm=240 / bar_seconds, beat_stability=0.0,
        beats=[i * bar_seconds / 4 for i in range(4 * bars + 1)],
        downbeats=[i * bar_seconds for i in range(bars + 1)],
        key_pc=0, key_mode="major", key_confidence=0.8, lufs=-9.0,
        bar_energy_db=[-2.0] * bars, bar_bass_db=bass, bar_harmonic_db=[-8.0] * bars,
    )


class BassSwapTest(unittest.TestCase):
    def test_arrival_marker_matches_the_rendered_swap(self):
        length = 8
        vocals = SimpleNamespace(lines=[], phrases=[], breaks=[], bar_activity=[])
        for ratio, arrival in ((0.5, 6), (1.0, 4), (2.0, 2)):
            a = track("A", 2.0, [-4.0] * 32)
            b = track("B", 2.0 * ratio, [-16.0] * arrival + [-3.0] * (32 - arrival))
            chosen = _low_end_entry(a, b, 0, 0, length, ratio)
            self.assertEqual(chosen, arrival)
            for move in ("blend", "bass_swap", "filter_swap", "ride"):
                with self.subTest(ratio=ratio, move=move):
                    outgoing = Deck(a, 0.0, a.duration, anchors=[(0.0, 0.0), (16.0, 16.08)])
                    plan = TransitionPlan(
                        move, 0, 0, length, ratio, 0.0, 0, 6.0, [],
                        extra={"drop": int(length / ratio), "bass_swap_b_bar": chosen},
                    )
                    incoming, start, end = attach(
                        outgoing, b, plan, vocals, vocals, 1.0, 1.0, (0.0, b.duration), {},
                    )
                    mix = Mix([outgoing, incoming], [Transition(0, 1, plan, start, end)])
                    with patch("mydj.finewave.for_deck", return_value=[]):
                        wire = timeline(mix)
                    swap = plan.extra["t_bass_swap"]
                    self.assertAlmostEqual(swap, float(incoming.to_global(b.downbeats[arrival])))
                    self.assertIn(wire["transitions"][0]["bass_swap"], wire["decks"][1]["grid"]["bars"])
                    self.assertLess(start, swap)
                    self.assertLess(swap, end)
                    t0, t1 = (t for t, _ in outgoing.env["low"][:2])
                    self.assertEqual(outgoing.env["low"][:2], [(t0, 1.0), (t1, 0.0)])
                    self.assertEqual(incoming.env["low"][:2], [(t0, 0.0), (t1, 1.0)])

    def test_uncertain_arrival_keeps_the_fallback(self):
        a = track("A", 2.0, [-4.0] * 32)
        flat = track("Flat", 2.0, [-3.0] * 32)
        hit = track("Hit", 2.0, [-16.0] * 4 + [-1.0] + [-16.0] * 27)
        thin = track("Thin", 2.0, [-15.0] * 32)
        rise = track("Rise", 2.0, [-16.0] * 4 + [-3.0] * 28)
        for outgoing, incoming in ((a, flat), (a, hit), (thin, rise)):
            with self.subTest(outgoing=outgoing.title, incoming=incoming.title):
                self.assertIsNone(_low_end_entry(outgoing, incoming, 0, 0, 8, 1.0))


class LayerFitTest(unittest.TestCase):
    """The book rule: beatmix where one song is down to its beat, not over two full choruses."""

    @staticmethod
    def song(labels):
        return SimpleNamespace(label=lambda i: labels[min(max(i, 0), len(labels) - 1)])

    def test_two_full_sections_lose_and_a_beat_only_side_wins(self):
        from mydj.livemix import _layer_fit
        chorus = self.song(["chorus"] * 16)
        outro = self.song(["chorus"] * 8 + ["outro"] * 8)
        body_after_intro = self.song(["intro"] * 4 + ["verse"] * 12)
        why = []
        self.assertLess(_layer_fit(chorus, chorus, 4, 8, 4, 8, why), 0)
        self.assertGreater(_layer_fit(outro, chorus, 8, 16, 0, 4, why), 0)
        # B's lead-in is its intro and it lands on its verse: fine.
        self.assertGreater(_layer_fit(chorus, body_after_intro, 0, 4, 0, 4, why), 0)

    def test_no_bonus_for_landing_inside_an_intro(self):
        from mydj.livemix import _layer_fit
        chorus = self.song(["chorus"] * 16)
        long_intro = self.song(["intro"] * 12 + ["verse"] * 4)
        self.assertEqual(_layer_fit(chorus, long_intro, 0, 4, 0, 4, []), 0.0)


if __name__ == "__main__":
    unittest.main()
