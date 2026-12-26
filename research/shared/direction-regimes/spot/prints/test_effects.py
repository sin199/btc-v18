"""Test reference semantics, strict correctness and the non-trading oracle bound."""
from itertools import combinations
import unittest
import numpy as np
import pandas as pd

from spot.prints.quote import next_price, barrier
from spot.prints.effects import boundary, side_terms


class References(unittest.TestCase):
    def test_wait_limit(self):
        x = np.zeros((3, 60, 14), dtype='int64')
        x[0, 29, [9, 10]] = [29999, 87]
        x[1, 30, [9, 10]] = [30000, 89]
        x[2, 20, [9, 10, 13]] = [20000, 91, 1]
        x[0, 25, 13] = 1
        now, price, jumped = next_price(x, 20, 9)
        self.assertEqual(now.tolist(), [29999, 0, 20000])
        self.assertEqual(price.tolist(), [87, 0, 91])
        self.assertEqual(jumped.tolist(), [1, 0, 1])

    def test_ambiguous_bars(self):
        x = np.zeros((3, 2, 14), dtype='int64')
        x[0, 1, [2, 3, 7]] = [1002, 998, 2]
        x[1, 0, [2, 3, 7]] = [1003, 999, 3]
        at, s = barrier(x, np.array([1000]*3))
        self.assertEqual(at.tolist(), [1, 0, -1])
        self.assertEqual(s.tolist(), [0, 1, 0])

    def test_matched(self):
        q = pd.DataFrame(dict(start_buy=[1001, 1001, 0, 1001], start_sell=999, finish_buy=1001,
                              finish_sell=1002, entry=1000, end=1003, funding_usdt=.01,
                              start_buy_ms=150001, finish_sell_ms=1950002, start_sell_ms=150004,
                              finish_buy_ms=1950007, lag=150, t=0, start_buy_jump=0, start_sell_jump=0,
                              finish_buy_jump=0, finish_sell_jump=0))
        m = side_terms(q, np.array([1, -1, 1, 0]))
        self.assertEqual(m['right'].tolist(), [True, False, False, False])
        self.assertEqual(m['missing'].tolist(), [False, False, True, False])
        self.assertEqual(m['abstain'].tolist(), [False, False, False, True])
        self.assertAlmostEqual(m['net_bp'][0], -7*2003/1001)
        self.assertAlmostEqual(m['net_bp'][1], -10000/999 - 7*2000/999)

    def test_oracle_against_exhaustive_subsets(self):
        rng = np.random.default_rng(712)
        for n in range(1, 10):
            for _ in range(12):
                u, v = rng.random((2, n)) > .4
                for size in range(1, n+1):
                    a = boundary(u, v, size)
                    w = np.array(list(combinations(range(n), size)))
                    self.assertEqual(a['max_joint'], (u[w] & v[w]).sum(1).max())
                    self.assertEqual(a['max_weaker_separate'],
                                     np.minimum(u[w].sum(1), v[w].sum(1)).max())
        self.assertFalse(boundary(u, v, 10)['enough'])


if __name__ == '__main__':
    unittest.main()
