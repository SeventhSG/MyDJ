import unittest

import numpy as np

from mydj import genre, genrenet, words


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


class MidSentence(unittest.TestCase):
    def setUp(self):
        self.w = [words.Word(10 + 0.3 * i, 10.25 + 0.3 * i, "word", 0.9) for i in range(20)]

    def test_inside_a_sentence(self):
        self.assertTrue(words.mid_sentence(self.w, 13.0))

    def test_start_pickup_and_silence_are_fine(self):
        self.assertFalse(words.mid_sentence(self.w, 10.0))
        self.assertFalse(words.mid_sentence(self.w, 10.4))
        self.assertFalse(words.mid_sentence(self.w, 30.0))
        self.assertFalse(words.mid_sentence(None, 13.0))


if __name__ == "__main__":
    unittest.main()
