"""Synthetic prefix and boundary checks for the two V21 entry rules."""
import unittest

import numpy as np

from entry8 import entries

NOT_FOUND = (-1, -1)


def tape(side, *moves):
    close = 100. + side * np.asarray(moves, dtype=float)
    return np.column_stack((close, close+1, close-1, close, np.ones(len(close))))


def assess(path, side, atr=4.):
    return entries(path, side, 100., atr, 95., 105.)


class Entry8Test(unittest.TestCase):
    def test_first_confirmation_and_truncation(self):
        for side in (-1, 1):
            p = tape(side, 0, -2, -1, 0, 5, 6, -3, 7, 8)
            for length in range(len(p)+1):
                answer = assess(p[:length], side)
                self.assertEqual(answer["pull"], (3,5) if length>=4 else NOT_FOUND)
                self.assertEqual(answer["break"], (5,7) if length>=6 else NOT_FOUND)

    def test_later_close_required(self):
        for side in (-1, 1):
            p = tape(side, 0, 0)
            p[0,1:3] = [120.,80.]  # A wick cannot arm a pullback or confirm a break.
            self.assertEqual(assess(p,side), {"pull":NOT_FOUND, "break":NOT_FOUND})
            self.assertEqual(assess(p[:1],side,0)["pull"], NOT_FOUND)
            self.assertEqual(assess(p,side,0)["pull"], (1,3))

    def test_independent_rules_and_no_future_volume_filter(self):
        for side in (-1, 1):
            p = tape(side, -2, 6, 0, -8, 7)
            p[2:,4] = 0
            self.assertEqual(assess(p,side), {"pull":(1,3), "break":(1,3)})
            p = tape(side, 6, -2, 0)
            self.assertEqual(assess(p,side), {"pull":(2,4), "break":(0,2)})

    def test_zero_volume_ignored_on_both_legs(self):
        for side in (-1, 1):
            p = tape(side, -3, 0, -2, 7, -1, 0, 6)
            p[[0,3],4] = 0
            self.assertEqual(assess(p,side), {"pull":(5,7), "break":(6,8)})

    def test_final_eligible_confirmation(self):
        for side in (-1, 1):
            p = np.repeat(tape(side,0), 96, axis=0)
            p[10:13] = tape(side, -2, 6, 7)
            self.assertEqual(assess(p,side), {"pull":(11,13), "break":(11,13)})
            p[11] = tape(side,-1)[0]
            self.assertEqual(assess(p,side), {"pull":NOT_FOUND, "break":NOT_FOUND})

    def test_absolute_price_tolerance(self):
        for side in (-1, 1):
            p = tape(side, -2+5e-9, -2e-8, -5e-9, 5, 5+5e-9, 5+2e-8)
            self.assertEqual(assess(p,side), {"pull":(2,4), "break":(5,7)})
            q = tape(side, -2+2e-8, 0)
            self.assertEqual(assess(q,side)["pull"], NOT_FOUND)


if __name__ == "__main__":
    unittest.main()
