import unittest

import numpy as np

from data import CUT, DAY, M
from native_fit import decide, fit, train_labels


class TestNative(unittest.TestCase):
    def test_double_label(self):
        p = np.full(250, 100)
        p[32] += 1
        p[35] -= 1
        p[92] += 1
        p[95] += 1
        p[125] = 0
        p[212] -= 1
        p[215] -= 1
        t = CUT[0]+np.arange(4)*60*M
        ok, labels = train_labels(p, t, CUT[0]+9*DAY)
        self.assertEqual(ok.tolist(), [True, True, False, True])
        self.assertEqual(labels.tolist(), [[0, 0], [1, 0], [0, 1]])
        with self.assertRaises(ValueError):
            train_labels(p, t, t[-1]+7*DAY+35*M)

    def test_upper_lower(self):
        s = np.zeros(725)
        s[100:112] = .3
        s[200:212] = -.3
        s[-5:] = [.29, .3, -.29, -.3, 0]
        lo, hi, use = decide(s)
        self.assertEqual(use.tolist(), [False, True, False, True, False])
        self.assertTrue((lo == -.3).all() and (hi == .3).all())
        s[-1] = .9
        self.assertTrue(np.array_equal(use[:-1], decide(s)[2][:-1]))

    def test_unpenalized_intercept(self):
        x = np.column_stack([np.ones(4), np.zeros((4, 3))])
        beta = fit(x, np.array([0, 1, 1, 1]))
        np.testing.assert_allclose(beta, [np.log(3), 0, 0, 0], atol=1e-10)
