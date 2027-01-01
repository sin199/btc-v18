import itertools
import unittest
from fractions import Fraction

import numpy as np

from rank import frontier, limits


def brute(s, y, sign, fixed):
    # 0=keep, 1=skip, 2=reverse. Enumerate all assignments to distinct score values.
    values = sorted(set(s))
    for actions in itertools.product(range(1 if fixed else 3), repeat=len(values)):
        if tuple(sorted(actions)) != actions:
            continue
        side = np.array([sign*(1-actions[values.index(score)]) for score in s])
        keep = side != 0
        a, b = (side[keep, None] == y[keep]).sum(axis=0)
        yield int(keep.sum()), int(a), int(b)


class Bound(unittest.TestCase):
    def test_exhaustive_against_frontier(self):
        rng = np.random.default_rng(73)
        for _ in range(50):
            s = rng.integers(0, 4, size=7)
            y = rng.integers(-1, 2, size=(7, 2))
            for fixed in (True, False):
                a = frontier(s[:4], y[:4], -1)
                b = frontier(s[4:], y[4:], 1, fixed=fixed)
                feasible = []
                for u, v in itertools.product(brute(s[:4], y[:4], -1, False),
                                              brute(s[4:], y[4:], 1, fixed)):
                    n, p, q = (i+j for i, j in zip(u, v))
                    if n:
                        feasible.append((Fraction(min(p, q), n), n, Fraction(p+q, 2*n)))
                for row in limits(a, b, range(1, 8)):
                    eligible = [t for t in feasible if t[1] >= row["floor"]]
                    r, n, _ = max(eligible)
                    self.assertEqual((Fraction(row["hits"], row["n"]), row["n"]), (r, n))
                    self.assertEqual(row["upper"], float(max(t[2] for t in eligible)))

    def test_indivisible_tie(self):
        x = frontier(np.array([1., 1.]), np.array([[1, 1], [-1, -1]]), 1)
        self.assertNotIn(1, x)
        self.assertEqual(x[2], [(1, 1)])

    def test_no_credit_for_flat(self):
        self.assertEqual(frontier(np.array([1]), np.array([[0, 0]]), 1)[1], [(0, 0)])
