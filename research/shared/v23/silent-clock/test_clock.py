import unittest
from itertools import combinations

import numpy as np
import pandas as pd

from predict import CUT, DAY, M, edges, issue, cutoff, labels


class Clock(unittest.TestCase):
    def test_unsent_does_not_spend_hour(self):
        t = CUT[4]+M*np.array([0, 5, 60, 65, 120])
        gate = np.array([0, 1, 1, 1, 1])
        np.testing.assert_array_equal(issue(t, np.ones(5))*gate, [0, 0, 1, 0, 1])
        np.testing.assert_array_equal(issue(t, gate), [0, 1, 0, 1, 0])

    def test_quarter_not_reset(self):
        t = CUT[5]+M*np.array([-5, 0, 50, 55])
        np.testing.assert_array_equal(issue(t, np.ones(len(t))), [1, 0, 0, 1])

    def test_threshold_with_ties(self):
        t = CUT[4]+M*np.array([0, 10, 60, 70, 120])
        self.assertEqual(cutoff(t, np.array([3, 4, 3, 3, 2]), 2), 3)
        with self.assertRaises(ValueError):
            cutoff(t, np.arange(5), 4)

    def test_cutoff_by_exhaustive_sets(self):
        rng = np.random.default_rng(513)
        for _ in range(60):
            t = CUT[4]+M*np.cumsum(rng.integers(1, 15, 8)*5)
            s = rng.integers(0, 5, 8)
            for k in range(1, 5):
                valid = [min(s[list(c)]) for c in combinations(range(len(t)), k)
                         if np.all(np.diff(t[list(c)]) >= 60*M)]
                if valid:
                    self.assertEqual(cutoff(t, s, k), max(valid))
                else:
                    with self.assertRaises(ValueError):
                        cutoff(t, s, k)

    def test_no_future_bar(self):
        tape = np.full((67, 7), 10000)
        tape[:60, 1], tape[:60, 2] = 10005, 9970
        idx = np.array([65])
        before = edges(tape, tape, idx)
        self.assertEqual(before[1][0], 1)
        tape[65:] = 0
        for a, b in zip(before, edges(tape, tape, idx)):
            np.testing.assert_array_equal(a, b)

    def test_embargo(self):
        with self.assertRaises(ValueError):
            labels(pd.DataFrame(dict(t=[CUT[4]-7*DAY])), None, None, CUT[4])

    def test_bad_order(self):
        with self.assertRaises(ValueError):
            issue(np.array([1, 1]), np.ones(2))
