"""Silent checks for preference signals, startup, validation and live recovery."""
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from mydj import livemix, mood, movequality, ratings, serve, setprep
from mydj.render import Deck
from mydj.planner import TransitionPlan
from mydj.planner_vocal import TrackContext
from test_livemix_bass_swap import track


class LiveDjTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(serve, "cache_root", return_value=root))
        self.enterContext(patch.object(serve, "cap_cache"))
        self.enterContext(patch.object(ratings, "ratings_path", return_value=root / "ratings.jsonl"))
        self.enterContext(patch.object(ratings, "_memo", None))
        self.s = serve.Session(Mock())
        self.s.prerender = Mock()
        self.s.order = list("abcdefghi")
        for name in self.s.order:
            song = track(name, 2, [-3] * 32)
            self.s.ctx[name] = TrackContext(song)
            self.s.tracks[name] = song

    def test_bad_creativity_rejected_before_learning(self):
        for value in (True, -1, 101, 2.5, "high"):
            with self.assertRaises(ValueError):
                self.s.plan([], "auto", False, creativity=value)

    def test_journey_validation_and_interpolation(self):
        for bad in ([], "hype", [[1, 0], [100, 10]], [[0, 0], [99, 90]],
                    [[0, 0], [50, 20], [50, 10], [100, 90]], [[0, True], [100, 90]],
                    [[0, -1], [100, 90]], [[0, 45], [100, 101]], [[0, 0], [100, float("nan")]],
                    [[i, 50] for i in range(101)]):
            with self.assertRaisesRegex(ValueError, "timeline|Timeline"):
                self.s.plan([], "auto", False, journey=bad)
        arc = mood.parse_journey([[0, 0], [50, 100], [100, 0]])
        self.assertAlmostEqual(mood.arc_target(0.125, arc), -1.03125)
        self.assertEqual(mood.journey_moods(arc, 6), ["chill", "normal", "hype", "normal", "chill"])
        self.assertEqual(mood.journey_moods(arc, 2), ["chill"])

    def test_custom_curve_orders_both_short_and_long_sets(self):
        paths = self.s.order
        for i, p in enumerate(paths):
            self.s.tracks[p].bar_bass_db = [-32.0 + i * 3] * 32
        for y in (0, 100):
            curve = mood.parse_journey([[0, y], [100, 100 - y]])
            order = setprep.take(paths, self.s.ctx, {}, "auto", len(paths), journey=curve)
            self.assertEqual(sorted(order), paths)
            self.assertEqual(order[0] < order[-1], y == 0)
            with patch.object(livemix, "plan_move", return_value=None):
                short = livemix.plan_order([self.s.tracks[p] for p in paths[:3]],
                                           [self.s.ctx[p] for p in paths[:3]], journey=curve, log=lambda *_: None)
            self.assertEqual(short[0] < short[-1], y == 0)

    def test_keep_order_journey_across_batches(self):
        s = self.s
        paths = list(s.order)
        s._adopt = lambda mix: setattr(s, "mix", mix)
        curve = [[0, 0], [100, 100]]
        expected = mood.journey_moods(mood.parse_journey(curve), len(paths))
        with patch.object(livemix, "build_live_mix", return_value=NS(decks=[], transitions=[])) as build, \
                patch.object(serve, "timeline", return_value={}), patch.object(serve.threading, "Thread"):
            s.plan(paths, "auto", True, journey=curve)
            self.assertEqual(build.call_args.kwargs["moods"], expected[:s.HORIZON - 1])
            s._append_loop()
            self.assertEqual(s.order, paths)
            self.assertEqual(build.call_args.kwargs["moods"], expected)
            s.plan(paths[:4], "normal", True)
            self.assertIsNone(build.call_args.kwargs["moods"])
            self.assertFalse(s.journey_moves)

    def test_entire_selection_reaches_renderer(self):
        s = self.s
        paths = [str(i) for i in range(82)]
        for path in paths:
            s.tracks[path] = track(path, 2, [-3] * 32)
            s.ctx[path] = TrackContext(s.tracks[path])
        s._adopt = lambda mix: setattr(s, "mix", mix)
        sizes = []

        def build(tracks, *args, **kwargs):
            sizes.append(len(tracks))
            self.assertEqual(kwargs.get("set_length"), 82)
            return NS(decks=[NS(g_start=i * 90) for i in range(len(tracks))], transitions=[])

        with patch("mydj.livemix.build_live_mix", side_effect=build), \
                patch.object(serve, "timeline", side_effect=lambda mix, *_: {"decks": mix.decks}), \
                patch.object(serve.threading, "Thread"):
            for keep in (False, True):
                s.deck_files.clear()
                sizes.clear()
                result = s.plan(paths, "auto", keep, creativity=80)
                # Only the opening is planned before the set starts, but the whole selection shows.
                self.assertEqual(len(s.order), s.HORIZON)
                self.assertEqual(result["pending"], 82 - s.HORIZON)
                shown = s.order + [q["path"] for q in result["queue"]]
                self.assertEqual(sorted(shown), sorted(paths))
                if keep:
                    self.assertEqual(shown, paths)
                s._append_loop()
                self.assertEqual(s.order, shown)
                self.assertEqual(s._queue_info(), [])
                self.assertEqual(sizes[0], s.HORIZON)
                self.assertTrue(all(b - a <= s.CHUNK for a, b in zip(sizes, sizes[1:])))
                self.assertLessEqual(len(sizes), 1 + -(-(82 - s.HORIZON) // s.CHUNK))
                for i in range(82):
                    self.assertEqual(s._next_to_render(), i)
                    s.deck_files[i] = True
                self.assertIsNone(s._next_to_render())

    def test_energy_wave_has_room_to_recover(self):
        self.assertLess(mood.arc_target(0.6, "wave"), mood.arc_target(0.43, "wave"))
        self.assertGreater(mood.arc_target(0.88, "wave"), mood.arc_target(0.43, "wave"))
        result = setprep.take(self.s.order, self.s.ctx, {}, "auto", 3)
        self.assertEqual(len(set(result)), 3)

    def test_skips_are_weak_and_never_override_a_vote(self):
        def score():
            p = TransitionPlan("blend", 0, 0, 2, 1, 0, 0, 0, [])
            ratings.adjust([p], "a", "b", "normal")
            return p.score
        ratings.record_skip("a", "b", "blend", "normal")
        self.assertEqual(score(), 0)
        ratings.record_skip("a", "b", "blend", "normal")
        self.assertLess(score(), 0)
        ratings.record("a", "b", "blend", "normal", 1)
        self.assertGreater(score(), 0)

    def test_judge_penalizes_a_cut_verse(self):
        raw = dict(score=74, notes=[], grade="C", verdict="clean")
        plan = NS(extra={"partial_verse": True}, technique="blend")
        self.assertEqual(movequality.judge_plan(raw, plan)["grade"], "D")

    def test_recovery_only_adopts_a_better_verified_move(self):
        s = self.s
        s.order = ["a", "b"]
        s.mix = old = NS(transitions=[NS(a=0, b=1, plan=NS(extra={"alternatives": ["blend"]}))])
        replacement = NS(decks=[Mock(), Mock()], transitions=[NS(plan=NS(extra={}, reasons=[]))])
        s._adopt = Mock()
        s._prepare_file = Mock()
        s._score = Mock(side_effect=[{"score": 64}, {"score": 85}])
        with (patch("mydj.livemix.build_live_mix", return_value=replacement),
              patch.object(serve, "_deck_meta"), patch.object(serve, "timeline", return_value={})):
            self.assertFalse(s.change_move(0, "blend", old, 60))
            s._adopt.assert_not_called()
            self.assertTrue(s.change_move(0, "blend", old, 60))
            s._adopt.assert_called_once_with(replacement)
            with self.assertRaises(ValueError):
                s.change_move(0, "other", old)

    def test_reject_stale_or_already_buffered_change(self):
        s = self.s
        s.order = ["a", "b"]
        s.streaming = True
        s.play_t = 15
        old = NS(decks=[NS(g_start=0, loops=[])], transitions=[NS(plan=NS(extra={"alternatives": ["cut"]}))])
        with self.assertRaises(ValueError):
            s.change_move(0, "cut", old)
        s.mix = old
        new = NS(decks=[NS(g_start=1, loops=[])])
        with patch("mydj.livemix.build_live_mix", return_value=new):
            self.assertFalse(s.change_move(0, "cut", old))
