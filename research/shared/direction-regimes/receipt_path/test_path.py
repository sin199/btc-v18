"""Engine tests are synthetic and contain no return from the study."""
import unittest

import numpy as np
import pandas as pd

from . import grade as g
from . import path as p


class TestLookup(unittest.TestCase):
    def test_empty_tape(self):
        a = np.array([], dtype=np.int64)
        for value in p.lookup(a, a, np.array([120000, 200000, 300000])):
            self.assertEqual(value.tolist(), [0, 0, 0])

    def test_deadline(self):
        a = np.array([130000, 141000, 309999])
        time, value = p.lookup(a, np.array([11, 22, 33]),
                               np.array([120000, 120001, 130000, 130001, 131000, 131001, 300000]))
        self.assertEqual(time.tolist(), [0, 130000, 130000, 0, 0, 141000, 309999])
        self.assertEqual(value.tolist(), [0, 11, 11, 0, 0, 22, 33])

    def test_piecewise_equals_dense(self):
        rng = np.random.default_rng(20261229)
        all_lags = np.arange(p.L, p.H+1)
        for n in (0, 3, 26, 205, 2401):
            pair = [np.sort(rng.choice(np.arange(p.L, p.H+10000), n, replace=False)) for _ in range(2)]
            left, length = p.pieces(*pair, 120001, 122220, 245001)
            for q in pair:
                a, _ = p.lookup(q, q, left)
                ref = np.full(p.H+10000-p.L, p.H+10000)
                ref[q-p.L] = q
                candidate = np.minimum.accumulate(ref[::-1])[::-1][:len(all_lags)]
                expect = np.where(candidate-all_lags < 10000, candidate, 0)
                np.testing.assert_array_equal(np.repeat(a, length), expect)
                arr = np.zeros(len(all_lags), dtype=np.int16)
                p.differences(arr, left, (a != 0) & (left >= 120001) & (left < 122220))
                np.testing.assert_array_equal(arr.cumsum(), (expect != 0) & (all_lags >= 120001) & (all_lags < 122220))

    def test_attribution(self):
        for new, reason in (((110, 110), "entry"), ((101, 100), "end"), ((110, 100), "both"),
                            ((106, 104), "neither"), ((0, 103), "unpriced")):
            for side in (1, -1):
                a = np.array([100, new[0], 100])
                b = np.array([110, new[1], 110])
                if side < 0:
                    a, b = np.where(a, 300-a, 0), np.where(b, 300-b, 0)
                self.assertEqual(p.attribution([120000, 155600, 300000], a, b, side,
                                               np.array([True, False, True])), (155600, reason))

    def test_same_second_both(self):
        h = np.full(2100, 10000000)
        lo = h.copy()
        h[420], lo[420] = 10020000, 9980000
        a = (p.GRID, np.full(181, 10000000))
        b = (p.GRID, np.full(181, 10000001))
        got = p.seconds(99, a, b, 10000000, h, lo)
        self.assertEqual(got[0, -3:].tolist(), [-1, 300, 0])
        self.assertEqual(got[-1, -3:].tolist(), [-1, 120, 0])
        lo[420] = 10000000
        h[120] = lo[120] = 10000000
        h[0] = lo[0] = 0
        got = p.seconds(99, a, b, 10000000, h, lo)
        self.assertEqual(got[0, -3:].tolist(), [-1, 300, 1])
        h[119] = 10020000
        self.assertEqual(p.seconds(99, a, b, 10000000, h, lo)[0, -3:].tolist(), [119, 300, 1])
        h[119] = 10000000
        h[120] = 10020000
        got = p.seconds(99, a, b, 10000000, h, lo)
        self.assertEqual(got[0, -3:].tolist(), [-1, 0, 1])
        self.assertEqual(got[1, -3:].tolist(), [120, 299, 1])

    def test_one_ms_failure(self):
        a = (np.array([120123, 120124, *range(121000, 300001, 1000)]),
             np.array([100, 101, *([100]*180)]))
        b = (p.GRID, np.full(181, 101))
        frame = dict(d=123, X=1, anchor=100, available=p.L, expires=120125, reverse_expires=p.H+1,
                     window="primary", Wait="1", Swap="0")
        grid = np.zeros((2, 2, 2, 2, 2, p.H-p.L+1), dtype=np.int16)
        r, _ = p.account(frame, a, b, np.full(2100, 100), np.full(2100, 100), grid)
        self.assertEqual((r["both"], r["always"], r["all_seconds"], r["first_failure"], r["cause"]),
                         (1, 0, 1, 120124, "entry"))
        self.assertEqual((r["flat_ms"], r["right_ms"], r["issued_ms"], r["kept_right_ms"]), (1, 180000, 125, 124))
        self.assertEqual(grid[0, 0, 1, 0].cumsum(axis=-1).sum(axis=1).tolist(), [125, 124])


class TestGrade(unittest.TestCase):
    def test_payment(self):
        got = g.payments(np.array([1, 2, 3, 4, 0]), np.array([2, 3, 4, 5, 5]),
                         np.array([True]*4+[False]), np.array([2, 5]), np.array([0.125, -0.017]))
        self.assertEqual(got[0].tolist(), [2, 0, 0, 5, 0])
        self.assertEqual(got[1].tolist(), [0.125, 0, 0, -0.017, 0])
        with self.assertRaises(ValueError):
            g.payments(np.array([1]), np.array([5]), np.array([True]), np.array([2, 5]), np.array([1, 2]))

    def test_strict(self):
        values = [[11, 10000, 15, 10100, pre, hit, side] for pre, hit, side in
                  ((-1, 300, 1), (-1, 1799, 1), (-1, 1800, 1), (-1, 299, 1), (0, 310, 1),
                   (-1, 310, 0), (-1, 310, -1))]
        values += [[0, 0, 15, 11111, -1, 300, 1], [11, 10000, 15, 10000, -1, 300, 1]]
        got = g.economics(np.array(values), np.array([15]), np.array([2]))
        self.assertEqual(got["early"].tolist(), [1, 1, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(got["actual"][-2:].tolist(), [0, 0])
        self.assertTrue(np.isnan(got["fee"][-2]))
        self.assertEqual(got["fee"][0], 2.0)
        self.assertEqual(got["turnover"][0], 2.01)

    def test_gates_and_no_refill(self):
        rows = []
        for i in range(2):
            rows.append(dict(window="primary", minutes=2, month="2024-01", d=4000000*i,
                             X=1-2*i, B=1, fade=-1, Wait=1, Swap=1, guard=i, reverse=1-i,
                             actual=1, early=1, pre_sec=-1, hit_sec=300, first_side=1, entry=10000,
                             priced=1, event=44, move=100., fee=2., turnover=2.01))
        data = g.decisions(pd.DataFrame(rows))
        main = g.report(data, False).set_index(g.KEY).loc["primary", "Wait", 2, "Guard", "all"]
        self.assertEqual((main.issued, main.cancelled, main.cancelled_right, main.right, main.n), (1, 1, 1, 0, 2))
        self.assertAlmostEqual(main.net7, -100+2-7*2.01)
        self.assertAlmostEqual(main.net15, -100+2-15*2.01)
        monthly = g.report(data, True)
        self.assertEqual(len(monthly), 36*2*2*9*3)
        self.assertTrue(monthly[monthly.month.eq("2024-03")].issued.eq(0).all())


if __name__ == "__main__":
    unittest.main()
