import unittest

import numpy as np
import pandas as pd

from data import CUT, DAY, M
from predict import targets, choose, interior, opposed, split, ridge, SCORES


class Forecast(unittest.TestCase):
    def test_two_clocks(self):
        a = pd.DataFrame(dict(t=range(5), entry=10, exit=11, usable_side=[1, -1, 1, -1, 0],
                              actual=[1, -1, 1, -1, 1], first=[6, 6, 5, 7, -1]))
        b = a.copy()
        b.loc[0, "usable_side"] = 0
        b.loc[3, "actual"] = 1
        b.loc[3, "usable_side"] = 1
        b.loc[4, "exit"] = 0
        valid, y = targets(a, b)
        frame = pd.DataFrame(y, columns=SCORES[:4])
        self.assertEqual(list(valid), [True, True, True, True, False])
        self.assertEqual(list(frame.jp), [0]*5)
        self.assertEqual(list(frame.jm), [0, 1, 0, 0, 0])
        self.assertEqual(frame.bp[3], .5)
        with self.assertRaises(ValueError):
            targets(a, b.iloc[::-1])

    def test_ranking(self):
        q = pd.DataFrame(dict(jp=[.3, .1, .2], jm=[.3, .2, -.1], e=[1, 1, -1]))
        self.assertEqual(list(choose(q, "j")), [-1, -1, 1])

    def test_inner_bounds(self):
        p = np.full(7, 10000)
        h = p+np.array([10, 11, 51, 10, 15, 12, 20])
        l = p-np.array([30, 29, 51, 10, 10, 8, 10])
        hi = p.copy()
        hi[-1] = h[-1]
        actual = interior(np.ones(7, dtype=bool), h, l, hi, p, p)
        self.assertEqual(actual.tolist(), [0, 1, 0, -1, -1, 0, 0])

    def test_opposed(self):
        a = np.zeros((31, 7), dtype=np.int64)
        a[:, 4] = 10**12
        a[:, 5] = a[:, 4]//2
        a[:, 0] = a[:, 3] = 10**7
        a[[0, 25, 26, 27, 28, 30], 3] += [10**6, -10**6, 1, -1, 0, 1]
        a[[0, 26, 30], 5] = 0
        a[[25, 27, 28], 5] = 10**12
        x, z = opposed(a, np.array([30]))
        self.assertAlmostEqual(x[0], .2)
        self.assertAlmostEqual(z[0], 0)
        # Current-minute data must not enter either window.
        a[30] *= 2
        np.testing.assert_array_equal([x, z], opposed(a, np.array([30])))

    def test_embargo(self):
        q = pd.DataFrame(dict(t=np.arange(CUT[0], CUT[5]+M, 60*M)))
        fit, cal, test = split(q, 4)
        self.assertEqual(fit.t.min(), CUT[0])
        self.assertEqual(fit.t.max(), CUT[3]-7*DAY-60*M)
        self.assertEqual(cal.t.min(), CUT[3])
        self.assertEqual(cal.t.max(), CUT[4]-7*DAY-60*M)
        self.assertEqual(test.t.min(), CUT[4])
        self.assertEqual(test.t.max(), CUT[5]-60*M)

    def test_no_test_scaling(self):
        x = np.array([[1., 2.], [1., 3.], [1., 4.]])
        y = np.eye(3)
        z = np.array([[1., 5.]])
        np.testing.assert_equal(ridge(x, y, z), ridge(x, y, np.vstack([z, -1e6*z]))[:1])
