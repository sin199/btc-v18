import itertools
import unittest

import numpy as np
import pandas as pd

from .check_results import classify
from .consensus import endpoints, outside
from .score import gates
from .spread import bounds, pieces, BEGIN, LAST


class ReceiptBounds(unittest.TestCase):
    def test_proof_against_individual_timings(self):
        # A long first plateau followed by four single milliseconds.
        ends = np.arange(LAST-4, LAST+1)
        edges = np.array([BEGIN, *ends[1:]])
        for seed in range(12):
            grid = np.random.default_rng(seed).integers(-1, 2, size=(5, 3))
            value, tie, better = bounds(edges, grid)
            brute = [[] for _ in range(5)]
            for seconds in itertools.product(range(5), repeat=3):
                s = sum(grid[i, j] for j, i in enumerate(seconds))
                for w in range(max(seconds)-min(seconds), 5):
                    brute[w].append(s)
            for k, scores in enumerate(brute):
                self.assertEqual(value(k), (min(scores), max(scores)))
            for level, calculated in [(0, tie), (1, better)]:
                self.assertEqual(calculated, next((i for i, u in enumerate(brute) if max(u) >= level), None))

    def test_print_validity_and_closed_gap(self):
        times = BEGIN + np.array([0, 1, 1, 15000])
        start, price, flag = pieces(times, np.array([3, 4, 5, 6]), times[:1], times[1:2], 0)
        i = np.searchsorted(start, BEGIN + np.array([0, 1, 2, 5000, 5001, 15001]), side="right") - 1
        self.assertEqual(price[i].tolist(), [3, 4, 0, 0, 6, 0])
        self.assertEqual(flag[i].tolist(), [True, True, False, False, False, False])


class Correctness(unittest.TestCase):
    def test_boundary_labels_and_absent_sign(self):
        d = np.array([1, -1, 0, 1, 1, -1, -1, -1])
        result = classify(d, np.full(8, 100), np.array([110, 90, 120, 100, 120, 80, 80, 80]),
                          np.array([-1]*7+[0]), np.array([299, 300, 500, 450, 340, 1799, 1100, 330]),
                          np.array([1, -1, 1, 1, -1, -1, 0, -1]))
        for k, expected in dict(right=[0, 1, 4, 5, 6, 7], early=[1, 5], flat=[3],
                                abstain=[2], recover=[4], tie=[6]).items():
            self.assertEqual(np.flatnonzero(result[k]).tolist(), expected)

    def test_aggregate_rate_cannot_replace_side_rate(self):
        df = pd.DataFrame([dict(model="X", panel="H", window="primary", lag=lag, group=g, n=n, right=r)
                           for lag in [180, 360] for g, n, r in [("long",200,140), ("short",400,300),
                                                                  ("all",600,440)]])
        intervals = pd.DataFrame(dict(lag=[180]*4+[360]*4, low=[.01]*8, delta=[.03]*8))
        self.assertTrue(gates(df, intervals)["pass_all"])
        df.loc[0, "right"] -= 1
        df.loc[2, "right"] -= 1
        self.assertFalse(gates(df, intervals)["accuracy"])
        intervals.loc[5, "delta"] = 0
        self.assertFalse(gates(df, intervals)["slow"])


class Feasibility(unittest.TestCase):
    def test_small_exhaustive_instances(self):
        rng = np.random.default_rng(1068)
        for n in range(2, 10):
            choices = np.array(list(itertools.product([-1, 1], repeat=n)))
            for _ in range(12):
                truth = rng.choice([-1, 1], (n, 2))
                old = rng.choice([-1, 1], n)
                free = rng.integers(0, 2, n).astype(bool)
                changed = ((choices != old) & ~free).sum(axis=1)
                hits = (choices[:, :, None] == truth)
                fixed = hits[changed == 0].sum(axis=1)
                a, b, _, joint = endpoints(old, free, truth)
                self.assertEqual((a, b), tuple(fixed.max(axis=0)))
                self.assertEqual(joint, fixed.min(axis=1).max())
                for by_side in [False, True]:
                    valid = (hits.sum(axis=1) * 10 >= 7*n).all(axis=1)
                    if by_side:
                        for side in (-1, 1):
                            here = (choices == side)
                            valid &= here.any(axis=1)
                            valid &= (10*(hits & here[:, :, None]).sum(axis=1) >=
                                      7*here.sum(axis=1)[:, None]).all(axis=1)
                    expected = int(changed[valid].min()) if valid.any() else -1
                    self.assertEqual(outside(old, free, truth, by_side, floor=1), expected)

    def test_unpriced_cannot_enter_two_outcome_bound(self):
        with self.assertRaises((ValueError, AssertionError, RuntimeError)):
            endpoints(np.array([1]), np.array([True]), np.array([[0, 1]]))
