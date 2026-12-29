"""Focused boundary cases. Fixtures have no market direction outcomes."""
from unittest import TestCase
import numpy as np
from .clock import bitcoin, exposure, cool, rank, within
from .common import M, PRIMARY, RECENT, END, verify, old_calendar


class Clock(TestCase):
    def test_pins_and_signed_old_calendar(self):
        verify("INPUTS", "DESIGN")
        d = old_calendar()
        self.assertEqual((len(d), int((d.d < RECENT).sum())), (1701, 1451))
        self.assertEqual(set(d.O), {-1, 1})

    def test_prior_only_ties_and_exact_lower_bound(self):
        old = 120*1440
        t = np.array([1, 2, 3, old+1, old+2])
        v = np.array([-3, 1, 2, 3, 2])
        n, higher = rank(t, v)
        self.assertEqual(n.tolist(), [0, 1, 2, 3, 3])
        self.assertEqual(higher.tolist(), [0, 1, 1, 1, 2])

    def test_cooldown_is_global_and_blocked_rows_do_not_reset(self):
        self.assertEqual(cool(np.array([1, 60, 61, 62, 121])).tolist(),
                         [True, False, True, False, True])

    def test_tail_is_truncated_only_at_two_window_ends(self):
        d = np.array([PRIMARY-M, PRIMARY, RECENT-36*M, RECENT-35*M,
                      RECENT, END-36*M, END-35*M])
        self.assertEqual(within(d).tolist(), [False, True, True, False, True, True, False])

    def test_margin_cutoff_and_missing_inside_window(self):
        a = np.zeros((100, 2), dtype="i8")
        d = np.array([90])
        a[85] = [92, 150]
        a[70] = [2, 52]
        a[86:] = -1
        self.assertEqual(exposure(a, d, 5)[1][0], -8)
        a[25, 0] = -1
        v, net = exposure(a, d, 5)
        self.assertFalse(v[0])
        self.assertEqual(net[0], 0)

    def test_quiet_exact_high_and_future_bars_invisible(self):
        a = np.full((73, 7), 500, dtype="i8")
        ix = np.array([70])
        a[69, 1] = 501
        a[70:] = 999
        ok, quiet = bitcoin(a, ix)
        self.assertTrue(ok[0] and quiet[0])
        a[69, 1] = 502
        self.assertFalse(bitcoin(a, ix)[1][0])
        a[9, 4] = 0
        self.assertFalse(bitcoin(a, ix)[0][0])
