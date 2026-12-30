import unittest

import numpy as np
from .receipts import path, find_wave, pricing, side_hits, M


class TestReceipts(unittest.TestCase):
    def test_first_and_late(self):
        a = np.full(35, 50000)
        b = a.copy()
        b[10] -= 100
        a[12] += 200
        hit = path(50000, 49800, a, b, 50000, 5, False, False, True)
        self.assertEqual((hit["first"], hit["touch_side"], hit["sustained"]), (5, -1, 1))
        self.assertEqual(path(50000, 50100, a, b, 50000, 5, False, False, True)["sustained"], 0)
        a[10] += 100
        r = path(50000, 50000, a, b, 50000, 5, False, False, True)
        self.assertEqual((r["state"], r["touch_side"]), ("both", 0))
        self.assertEqual(path(50000, 49000, a, b, 50000, 5, False, True, True)["state"], "unknown")
        self.assertEqual(path(0, 50000, a, b, 50000, 5, False, True, False)["actual"], 0)

    def test_expired_ignores_future(self):
        a = np.full(35, 50000)
        b = a.copy()
        self.assertEqual(side_hits(a, b, 50000), (-1, 0))
        a[4] += 100
        b[10] -= 150
        stale = path(50000, 49800, a, b, 50000, 5, False, False, True)
        self.assertEqual((stale["first"], stale["touch_side"], stale["fresh"], stale["eligible"]),
                         (5, -1, 0, 0))

    def test_exact_time_edges(self):
        v = np.array([4, 70, 140])*M
        self.assertEqual(find_wave(v, 0, 59000), -1)
        self.assertEqual(find_wave(v, 40*M), 1)
        self.assertEqual(find_wave(v, 40*M, 59000), -1)
        self.assertEqual(find_wave(v, 65*M), 1)
        self.assertEqual(find_wave(v, 66*M), -1)

    def test_payment_at_end_only(self):
        f = (np.array([100, 200, 300]), np.array([1., -2., 3.]))
        a = pricing(10000, 10100, 100, 200, f)
        self.assertEqual(a["event"], 200)
        self.assertAlmostEqual(a["fee"], -2.)
        self.assertAlmostEqual(a["move"], 100.)
        self.assertAlmostEqual(a["turns"], 2.01)
        self.assertEqual(pricing(10000, 9950, 101, 199, f)["fee"], 0)
        self.assertTrue(np.isnan(pricing(0, 9950, 0, 501, f)["fee"]))


if __name__ == "__main__":
    unittest.main()
