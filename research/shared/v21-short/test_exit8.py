"""Synthetic mirrored clocks and execution boundaries for V21 round eight."""
import unittest

import numpy as np

from exit8 import exits

END = (-1, 95, "expiry")


def path():
    return np.tile([100.,101.,99.,100.,1.], (96,1))


def candle(a, s, j, close, *, opened=0., high=None, low=None, volume=1.):
    """Displacements are positive in the position's favorable direction."""
    if high is None:
        high = max(opened, close)+1.
    if low is None:
        low = min(opened, close)-1.
    assert low <= min(opened, close) <= max(opened, close) <= high
    h,l = (high,low) if s==1 else (low,high)
    a[j] = [100+s*opened,100+s*h,100+s*l,100+s*close,volume]


def check(a,s):
    return exits(a,s,2.,95.,105.)


class TestExits(unittest.TestCase):
    def test_pre_entry_and_wicks_do_not_activate_or_invalidate(self):
        for s in (1,-1):
            a = path()
            candle(a,s,0,9)
            candle(a,s,1,0,high=12,low=-8)
            candle(a,s,5,-3)
            self.assertEqual(check(a,s), dict(invalid=END,reversal=END,both=END))

    def test_independent_first_hits_and_tie_priority(self):
        for s in (1,-1):
            a = path()
            candle(a,s,1,2)
            candle(a,s,4,-2)
            candle(a,s,5,-6)
            self.assertEqual(check(a,s), dict(invalid=(5,7,"invalid"),
                reversal=(4,6,"reversal"),both=(4,6,"reversal")))
            candle(a,s,4,-6)
            self.assertEqual(check(a,s), dict(invalid=(4,6,"invalid"),
                reversal=(4,6,"reversal"),both=(4,6,"invalid")))
            candle(a,s,1,-6)
            candle(a,s,5,2)
            candle(a,s,9,-2)
            self.assertEqual(check(a,s), dict(invalid=(1,3,"invalid"),
                reversal=(9,11,"reversal"),both=(1,3,"invalid")))

    def test_prior_three_must_be_completed_and_in_position(self):
        for s in (1,-1):
            a = path()
            candle(a,s,1,2)
            candle(a,s,3,-2)
            self.assertEqual(check(a,s)["reversal"],END)
            # Earlier wick, not earlier close, is the comparison boundary.
            candle(a,s,3,0,low=-4)
            candle(a,s,4,-3,low=-4)
            candle(a,s,5,-4)
            self.assertEqual(check(a,s)["reversal"],END)
            candle(a,s,5,-4.5)
            self.assertEqual(check(a,s)["reversal"],(5,7,"reversal"))

    def test_volume_gaps_reset_history_but_not_prior_activation(self):
        for s in (1,-1):
            a = path()
            candle(a,s,1,2,volume=0)
            candle(a,s,5,-2)
            self.assertEqual(check(a,s)["reversal"],END)
            candle(a,s,1,2)
            candle(a,s,4,-7,volume=0)
            candle(a,s,8,-4)
            self.assertEqual(check(a,s), dict(invalid=END,
                reversal=(8,10,"reversal"),both=(8,10,"reversal")))

    def test_last_executable_close_and_future_liquidity(self):
        for s in (1,-1):
            a = path()
            candle(a,s,90,2)
            candle(a,s,94,-7)
            candle(a,s,95,-8)
            self.assertEqual(check(a,s), dict(invalid=END,reversal=END,both=END))
            candle(a,s,93,-7)
            before = a.copy()
            ref = check(a,s)
            self.assertEqual(ref, dict(invalid=(93,95,"invalid"),
                reversal=(93,95,"reversal"),both=(93,95,"invalid")))
            np.testing.assert_array_equal(a,before)
            candle(a,s,94,20,volume=0)
            candle(a,s,95,30,volume=0)
            self.assertEqual(check(a,s),ref)

    def test_uses_actual_entry_open_and_absolute_tolerance(self):
        for s in (1,-1):
            a = path()
            candle(a,s,1,3,opened=2)
            candle(a,s,5,-2)
            self.assertEqual(check(a,s)["reversal"],END)
            candle(a,s,1,4-1e-9,opened=2)
            candle(a,s,5,-1-1e-9)
            self.assertEqual(check(a,s)["reversal"],END)
            candle(a,s,5,-1-1e-7)
            self.assertEqual(check(a,s)["reversal"],(5,7,"reversal"))
            candle(a,s,6,-5)
            candle(a,s,7,-5-1e-9)
            candle(a,s,8,-5-1e-7)
            self.assertEqual(check(a,s)["invalid"],(8,10,"invalid"))


if __name__=="__main__":
    unittest.main()
