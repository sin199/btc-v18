"""Synthetic mirrored price paths, with open-before-range precedence."""
import unittest

import numpy as np

from exits7 import fills


def candles(side, *rows):
    """Convert displacement candles to OHLCV for a 100 USDT entry."""
    data = []
    for opened, upper, lower, close, volume in rows:
        h, l = (upper, lower) if side == 1 else (lower, upper)
        data.append([100+side*x for x in (opened, h, l, close)]+[volume])
    return np.array(data, dtype=float)


class TestFills(unittest.TestCase):
    def test_initial_stop_precedes_any_favorable_close(self):
        for s in (1, -1):
            path = candles(s, (0, 7, -2, 6, 1), (6, 8, 5, 7, 1))
            for mode in ("stop", "lock", "trail", "half"):
                self.assertEqual(fills(path,s,2,mode), [(0,1.,100-2*s,"stop")])
            self.assertEqual(fills(path,s,0,"hold"), [(1,1.,100+7*s,"expiry")])

    def test_wick_does_not_activate_and_final_close_cannot_schedule(self):
        for s in (1, -1):
            path = candles(s, (0, 9, -1, 1, 1), (1, 6, -1, 3, 1))
            for mode in ("stop", "lock", "trail", "half"):
                self.assertEqual(fills(path,s,2,mode), [(1,1.,100+3*s,"expiry")])
            self.assertEqual(fills(path[:1],s,2,"half"), [(0,1.,100+s,"expiry")])

    def test_exact_trigger_then_open_preempts_half(self):
        for s in (1,-1):
            for delta, price, why in [(0,100.,"stop"),(-1e-9,100.,"stop"),
                                      (1e-9,100.,"stop"),(-1.,100-s,"gap")]:
                path = candles(s, (0, 8, -1, 2, 1), (delta, 4, -4, 2, 1))
                self.assertEqual(fills(path,s,2,"half"), [(1,1.,price,why)])

    def test_half_then_intrabar_stop(self):
        for s in (1,-1):
            path = candles(s, (0, 10, -1, 5, 1), (6, 8, 3, 4, 1))
            self.assertEqual(fills(path,s,2,"half"), [
                (1,.5,100+6*s,"half"), (1,.5,100+3*s,"stop")])
            self.assertEqual(fills(path,s,2,"trail"), [(1,1.,100+3*s,"stop")])
            self.assertEqual(fills(path,s,2,"lock"), [(1,1.,100+4*s,"expiry")])

    def test_best_close_tightens_once_and_never_loosens(self):
        for s in (1,-1):
            path = candles(s, (0, 5, -1, 2, 1), (2, 10, 1, 6, 1),
                           (6, 8, 5, 5, 1), (5, 6, 4, 5, 1))
            self.assertEqual(fills(path,s,2,"half"), [
                (1,.5,100+2*s,"half"), (3,.5,100+4*s,"stop")])
            self.assertEqual(fills(path,s,2,"trail"), [(3,1.,100+4*s,"stop")])
            path[3] = candles(s, (3, 6, 2, 5, 1))[0]
            self.assertEqual(fills(path,s,2,"half")[-1], (3,.5,100+3*s,"gap"))

    def test_missed_reduction_stays_missed_but_stop_remains(self):
        for s in (1,-1):
            path = candles(s, (0, 6, -1, 4, 1), (1, 20, -8, 19, 0),
                           (4, 7, 3, 6, 1), (5, 9, 4, 5, 1))
            self.assertEqual(fills(path,s,2,"half"), [(3,1.,100+4*s,"stop")])
            path[2] = candles(s, (1, 7, 0, 6, 1))[0]
            self.assertEqual(fills(path,s,2,"half"), [(2,1.,100+s,"gap")])

    def test_lock_does_not_trail_and_static_stop_never_moves(self):
        for s in (1,-1):
            path = candles(s, (0, 7, -1, 6, 1), (5, 9, 1e-9, 3, 1))
            self.assertEqual(fills(path,s,2,"lock"), [(1,1.,100.,"stop")])
            self.assertEqual(fills(path,s,2,"stop"), [(1,1.,100+3*s,"expiry")])
            path[1] = candles(s, (-4, 9, -5, 3, 1))[0]
            self.assertEqual(fills(path,s,2,"stop"), [(1,1.,100-4*s,"gap")])

    def test_half_and_expiry_on_same_last_bar(self):
        for s in (1,-1):
            path = candles(s, (0, 4, -1, 2-1e-9, 1), (2, 5, 1, 4, 1))
            before = path.copy()
            self.assertEqual(fills(path,s,2,"half"), [
                (1,.5,100+2*s,"half"), (1,.5,100+4*s,"expiry")])
            np.testing.assert_array_equal(path,before)

    def test_reject_bad_boundaries_and_invalid_modes(self):
        path = candles(1, (0, 4, -1, 3, 1), (3, 4, 1, 3, 1))
        for k in (0,1):
            bad = path.copy()
            bad[k,4] = 0
            for mode in ("hold", "stop", "lock", "trail", "half"):
                with self.assertRaises(ValueError):
                    fills(bad,1,0 if mode=="hold" else 2,mode)
        for side,dist,mode in [(1,0,"stop"), (1,-2,"half"), (0,2,"trail"), (1,2,"other")]:
            with self.assertRaises(ValueError):
                fills(path,side,dist,mode)


if __name__=="__main__":
    unittest.main()
