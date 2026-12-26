"""Small artificial edge cases only. No prices from these tests enter the research."""
import unittest
import numpy as np
import pandas as pd

from screen import MIN, bars, history, cool
from value import path


class Edges(unittest.TestCase):
    def test_cooldown_boundary_and_prefix(self):
        t = np.arange(10)*15*MIN
        yes = np.ones(10, dtype=bool)
        picked = cool(t, yes)
        self.assertEqual(np.flatnonzero(picked).tolist(), [0, 4, 8])
        for i in range(len(t)):
            np.testing.assert_array_equal(cool(t[:i], yes[:i]), picked[:i])

    def test_history_excludes_current(self):
        series = pd.Series(np.arange(674))
        valid = pd.Series(np.ones(674, bool))
        m = history(series, valid).max()
        self.assertTrue(pd.isna(m[659]))
        self.assertEqual(m[660], 659)
        self.assertEqual(m[673], 672)

    def test_quiet_strict(self):
        raw = np.tile([0., 100., 100.19, 99.81, 100., 1., 0.5], (12, 1))
        raw[4, 2] = 100.20
        raw[6, 3] = 99.80
        raw[11, 5:] = 0
        table = bars(raw)
        self.assertEqual(table.quiet.tolist(), [True, False, False, True])
        self.assertEqual(table.valid.tolist(), [True, True, True, False])

    def test_touches(self):
        prices = np.full((4, 40), 10000, dtype=np.int64)
        active = np.ones(40, dtype=bool)

        def result():
            return [x.item() for x in path(np.array([2]), 1, prices, active)]

        self.assertEqual(result(), [False, 0, -1])
        prices[1, 8] = 10020
        self.assertEqual(result(), [False, 1, 5])
        prices[2, 8] = 9980
        self.assertEqual(result(), [False, 2, 5])
        prices[2, 7] = 9980
        self.assertEqual(result(), [False, -1, 4])
        prices[1, 2] = 10020
        self.assertEqual(result(), [True, -1, 4])
        active[8] = False
        self.assertEqual(result(), [False, 3, -1])


if __name__ == '__main__':
    unittest.main()
