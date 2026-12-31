"""Silent checks on the taste model (mydj.tastemodel) and its switch."""
import os
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from mydj import livemix, tastemodel


def moves(*names):
    return [NS(technique=t, score=0.0, reasons=[]) for t in names]


class Taste(unittest.TestCase):
    def test_what_he_likes_goes_up_and_the_effect_is_bounded(self):
        with patch.dict(os.environ, {"MYDJ_TASTE": "1"}):
            c = moves("blend", "roll_drop", "ease", "scratch_out", "a new move")
            tastemodel.adjust(c)
        self.assertTrue(c[0].score > c[1].score > c[2].score)
        self.assertTrue(all(abs(p.score) <= tastemodel.CAP for p in c))
        self.assertNotEqual(c[0].score, 0.0)

    def test_switched_off_it_changes_nothing(self):
        with patch.dict(os.environ, {"MYDJ_TASTE": "0"}):
            c = moves("blend", "ease")
            tastemodel.adjust(c)
            self.assertNotIn("taste", livemix.__dict__["_switches"]() if "_switches" in livemix.__dict__ else ())
        self.assertEqual([p.score for p in c], [0.0, 0.0])

    def test_no_file_no_opinion(self):
        c = moves("ease")
        tastemodel.load.cache_clear()
        with patch.object(tastemodel, "FILE", Path("nothing.json")):
            tastemodel.adjust(c)
        tastemodel.load.cache_clear()
        self.assertEqual(c[0].score, 0.0)

    def test_on_unless_the_off_file_is_there(self):
        with patch.dict(os.environ):
            os.environ.pop("MYDJ_TASTE", None)
            for there in (True, False):
                with patch.object(tastemodel, "flag", lambda: NS(exists=lambda: there)):
                    self.assertEqual(tastemodel.on(), not there)


if __name__ == "__main__":
    unittest.main()
