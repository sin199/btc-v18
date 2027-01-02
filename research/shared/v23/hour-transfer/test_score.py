import unittest

import numpy as np
import pandas as pd

from data import CUT, M
from events import observe
from paper_metrics import auc, metrics
from score import pnl, coverage, count


class TestValuation(unittest.TestCase):
    def test_entry_excluded_exit_included(self):
        u = pd.DataFrame(dict(t=[0, 0, 0], lag=2, entry_ms=13, exit_ms=27,
                              entry=[10000, 10000, 0], exit=10010, side=[1, -1, 1]))
        pnl(u, np.array([2*M+13, 2*M+14, 32*M+27, 32*M+28]), np.array([4, 1, 2, 8]))
        self.assertEqual(u.events.tolist(), [2, 2, 0])
        np.testing.assert_equal(u.funding.to_numpy(), [3, -3, np.nan])
        np.testing.assert_equal(u.gross.to_numpy(), [10, -10, np.nan])

    def test_missing_and_flat_stay_in_denominator(self):
        q = dict(actual=np.array([0, 0, -1]), fresh=np.array([0, 1, 1]), events=np.array([0, 0, 1]),
                 strict_side=np.array([0, 0, -1]), gross_long=np.array([np.nan, 0, -28]),
                 funding_long=np.array([np.nan, 0, 2]))
        got = count(q, np.array([1, 1, -1]), np.ones(3, bool))
        self.assertEqual((got["hits"], got["missing"], got["accuracy"]), (1, 1, 1/3))
        self.assertEqual((got["net14"], got["net30"]), (1, -15))

    def test_touch_boundaries(self):
        tape = np.full((41, 7), 10000, np.int64)
        t = pd.DataFrame(dict(t=[CUT[0]], H=20000, L=0))
        prices = np.full(40, 10000, np.int64)
        prices[32] += 1
        ms = np.zeros(40, int)
        ms[2] = 50

        def outcome():
            return observe(t, 2, tape, (prices, ms, np.zeros(40, bool))).strict_side.iat[0]

        tape[8, 1] += 20
        self.assertEqual(outcome(), 0)  # At +5m but first trade is too early.
        ms[7] = 50
        self.assertEqual(outcome(), 1)
        tape[8, 2] -= 20
        self.assertEqual(outcome(), 0)  # Both sides inside the first touched bar.
        tape[8, 2] += 20
        tape[1, 1] += 20
        self.assertEqual(outcome(), 0)  # Already moved while alert in flight.

    def test_deadlines(self):
        times = np.arange(5)*60*M
        receipt = times+5*M
        wave = pd.DataFrame(dict(touch=receipt+np.array([5, 29, 4, 30, 14])*M,
                                 anchor=receipt-[0, 1, 0, 0, 0], side=[1, 1, 1, 1, -1]))
        result = list(coverage(times, np.ones(5), 5, wave))
        self.assertEqual(result[0], dict(side=0, waves=5, early=1, late=1, silent=2, wrong=1))
        self.assertEqual(result[2]["wrong"], 1)

    def test_average_rank(self):
        self.assertAlmostEqual(auc([0, 1, 1], [.2, .2, .7]), .75)
        self.assertTrue(np.isnan(auc([0, 0], [.2, .3])))

    def test_float32_logloss(self):
        p = np.tile(np.array([.4, .45], np.float32), 16)
        d = pd.DataFrame(dict(y=np.tile([0, 1], 16), p=p, fold=np.repeat(np.arange(16), 2)))
        expected = -np.log((1-float(p[0]))*float(p[1]))/2
        self.assertAlmostEqual(metrics(d)["logloss"], expected, places=14)
