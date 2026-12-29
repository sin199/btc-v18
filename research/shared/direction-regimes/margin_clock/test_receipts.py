from unittest import TestCase
import numpy as np
import pandas as pd
from .receipts import first, find_barriers, onset, funding, PRIMARY, START, M


class Receipts(TestCase):
    def test_cutoff_and_zero(self):
        data = dict(delay=np.array([0, 9999, 10000, 60000], np.uint16),
                    price=np.array([10, 11, 12, 0], np.uint32),
                    suspect=np.array([0, 1, 0, 1], np.uint8))
        stamp = PRIMARY+np.arange(4)*M
        t, p, flags = first(data, stamp)
        self.assertEqual(t.tolist(), [PRIMARY, PRIMARY+M+9999, 0, 0])
        self.assertEqual(p.tolist(), [10, 11, 0, 0])
        self.assertEqual(flags.sum(), 2)

    def test_same_minute_and_later_opposite(self):
        h = np.array([[1000, 1002], [1002, 1001], [1001, 1001], [1001, 1003]])
        lo = np.array([[1000, 998], [1000, 998], [999, 999], [998, 995]])
        k, side = find_barriers(h, lo, np.full(4, 1000))
        self.assertEqual(k.tolist(), [1, 0, -1, 0])
        self.assertEqual(side.tolist(), [0, 1, 0, -1])

    def test_minimum_five_minutes_and_clean_precondition(self):
        p = np.full((80, 7), 1000)
        d = np.array([START+12*M])
        def trial():
            return onset(p, d, 5, np.array([1000]))["early"].item()
        p[22, 1] = 1002
        self.assertEqual(trial(), 1)
        p[21, 1] = 1002
        self.assertEqual(trial(), 0)
        p[21, 1] = 1000
        p[12, 2] = 998
        self.assertEqual(trial(), 0)
        p[12, 2] = 1000
        p[40, 4] = 0
        self.assertEqual(trial(), 0)

    def test_fee_boundary_uses_actual_timestamp(self):
        f = pd.DataFrame(dict(event_ms=[501, 1500], mark=[10., 50.], rate=[.01, -.01]))
        ts, cash = funding(np.array([500, 501, 500, 600, 0]), np.array([501, 800, 500, 1500, 600]),
                           np.array([1, 1, 1, 1, 0], bool), f)
        self.assertEqual(ts.tolist(), [501, 0, 0, 1500, 0])
        np.testing.assert_allclose(cash, [10, 0, 0, -50, 0])
