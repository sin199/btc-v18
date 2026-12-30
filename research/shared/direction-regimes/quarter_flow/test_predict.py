import unittest
import numpy as np
import pandas as pd

from .predict import (M, START, PMIN, RMIN, reasons, first, heads, features, train_frame, rank)


class TestPredict(unittest.TestCase):
    def test_preceding_history_includes_boundary_and_ties(self):
        days = 120*1440
        d = np.array([0, 10, 30, days, days+5, days+10])
        v = np.array([4, 5, -5, 5, 5, 6])
        n, a = rank(d, v)
        self.assertEqual(n.tolist(), [0, 1, 2, 3, 3, 4])
        self.assertEqual(a.tolist(), [0, 0, 1, 2, 3, 0])

    def test_continuous_cooldown_and_censor(self):
        v = np.array([PMIN-10, PMIN, PMIN+55, PMIN+60, PMIN+120,
                      RMIN-41, RMIN-40, RMIN+4, RMIN+19, RMIN+180])
        z = np.ones(len(v))
        n = np.full(len(v), 4096)
        g = np.full(len(v), 149)
        n[4] -= 1
        g[-1] += 1
        self.assertEqual(reasons(v, z, n, g).tolist()[1:],
                         ["send", "cool", "send", "warm", "send", "end", "cool", "send", "rank"])

    def test_strict_pairs_and_touches(self):
        bars = np.full((240, 7), 50000, dtype=np.int64)
        bars[3, 1] = 50100
        bars[7, 2] = 49900
        bars[70, 1:3] = [50100, 49900]
        bars[125, 1] = 50100
        bars[172, 2] = 49900
        bars[225, 1] = 50099
        self.assertEqual(first(bars, np.array([2, 5, 55, 96, 142, 200])).tolist(), [1, -1, 0, 1, 0, 0])
        a, b = heads(bars, np.array([0, 50, 100, 150, 200]))
        self.assertEqual(a.tolist(), [[0, 0], [0, 0], [1, 0], [0, 1], [0, 0]])
        self.assertFalse(b.any())

    def test_lookahead_and_maturity(self):
        bars = np.full((1800, 7), 100, dtype=np.int64)
        grid = pd.DataFrame(dict(h=[100, 101, 102], ok=[1]*3, p=1, u=-2, c=-3, q=-2))
        t = START+(1440+138)*M
        orig = features(bars, grid)
        self.assertEqual(train_frame(bars, grid, t).h.tolist(), [100, 101])
        bars[102:, :] += 123
        np.testing.assert_array_equal(features(bars, grid), orig)
        bars[137, 4] = 0
        self.assertEqual(train_frame(bars, grid, t).h.tolist(), [100])


if __name__ == "__main__":
    unittest.main()
