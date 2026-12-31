from fractions import Fraction
from itertools import product
import unittest

import numpy as np

from vote import cells, answers


class Vote(unittest.TestCase):
    def test_every_small_rule(self):
        rng = np.random.default_rng(206)
        for _ in range(40):
            sides = rng.choice([-1, 1], size=(7, 2))
            y = rng.integers(-1, 2, size=(7, 2))
            states = sorted(set(map(tuple, sides)))
            scores = []
            for rule in product([-1, 0, 1], repeat=len(states)):
                pred = np.array([rule[states.index(tuple(row))] for row in sides])
                keep = pred != 0
                n = int(keep.sum())
                if n:
                    count = int((y[keep] == pred[keep, None]).sum(axis=0).min())
                    scores.append((Fraction(count, n), n))
            for row in answers(cells(sides, y), range(1, 8)):
                expected = max(s for s in scores if s[1] >= row["floor"])
                self.assertEqual((Fraction(int(row["hits"]), row["n"]), row["n"]), expected)
                self.assertGreaterEqual(row["relaxed"], row["rate"])

    def test_fixed_group_cannot_split(self):
        y = np.array([[1, -1], [1, -1]])
        row, = answers(cells(np.ones((2, 1)), y), [1])
        self.assertEqual((row["n"], row["hits"], row["relaxed"]), (2, 0, .5))

    def test_no_free_point_for_flat(self):
        y = np.array([[0, 0], [-1, -1]])
        row, = answers(cells(np.ones((2, 1)), y), [2])
        self.assertEqual((row["rate"], row["relaxed"]), (.5, .5))
