import unittest

import numpy as np

from mydj import genre, genrenet


class GenreNet(unittest.TestCase):
    def test_model_is_there_and_hears_a_song(self):
        z = genrenet.embed(np.random.default_rng(0).normal(0, 0.1, genrenet.SR * 40).astype(np.float32))
        self.assertEqual(len(z), 256)
        self.assertTrue(np.isfinite(z).all())
        self.assertIn(genrenet.label({"emb": z}, "en"), genre.GENRES)

    def test_no_embedding_means_no_opinion(self):
        self.assertIsNone(genrenet.label({}, "en"))
        self.assertIsNone(genrenet.label({"emb": [0.0] * 9}, "en"))

    def test_too_short_to_judge(self):
        self.assertIsNone(genrenet.embed(np.zeros(1000, np.float32)))


class Alike(unittest.TestCase):
    def test_same_opposite_and_missing(self):
        m = genrenet._data()["mean"][:256]
        x = np.random.default_rng(1).normal(size=256)
        s = genrenet.alike([list(m + x), list(m + 2 * x), list(m - x), None])
        self.assertAlmostEqual(s[0, 1], 1.0, places=5)
        self.assertAlmostEqual(s[0, 2], -1.0, places=5)
        self.assertTrue(np.isnan(s[0, 3]))

    def test_no_embedding_costs_nothing(self):
        from types import SimpleNamespace as NS
        from unittest import mock

        from mydj import genre, setprep
        with mock.patch.object(genre, "features", return_value={}):
            self.assertEqual(setprep.unlike_costs([NS(), NS()], [NS(vm=None)] * 2).max(), 0.0)


if __name__ == "__main__":
    unittest.main()
