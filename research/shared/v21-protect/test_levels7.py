"""Synthetic checks for hourly gaps, Wilder initialization and the four-hour clock."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from levels7 import levels, _atr14

_spec = spec_from_file_location("v21_states6", Path(__file__).resolve().parents[1]/"v21-consensus/states6.py")
states6 = module_from_spec(_spec)
_spec.loader.exec_module(states6)

STEP = 300_000
HOUR = 12*STEP


def tape(n):
    rng = np.random.default_rng(2107)
    c = 1000 + rng.normal(size=n).cumsum()
    return pd.DataFrame(dict(t=STEP*np.arange(n), o=c, h=c+1, l=c-1, c=c, v=1.))


class LevelsTest(unittest.TestCase):
    def test_atr_seed_and_recursion(self):
        close = np.array([100.,110.,97.]+[97.]*12+[117.,117.])
        high, low = close+1, close-1
        high[0] = 5000  # Initial high-low is never included in the seed.
        atr = _atr14(high, low, close)
        self.assertTrue(np.isnan(atr[:14]).all())
        self.assertEqual(atr[14], (11+14+12*2)/14)
        self.assertAlmostEqual(atr[15], (13*atr[14]+21)/14)
        self.assertAlmostEqual(atr[16], (13*atr[15]+2)/14)

    def test_completed_windows_and_zero_volume(self):
        bars = tape(48*200)
        bars[["o","h","l","c"]] = 100.
        bars["v"] = 0.
        x = levels(bars)
        self.assertFalse(x.rising.any())
        self.assertTrue((x.atr==0).all())
        bars.iloc[-48:,bars.columns.get_loc("v")] = 1.
        bars.loc[len(bars)-48,"h"] = 120
        bars.loc[len(bars)-1,"l"] = 70
        end = levels(bars).iloc[-1]
        self.assertEqual((end.name,end.high4,end.low4),(len(bars)*STEP,120,70))
        self.assertAlmostEqual(end.atr,(20/14)*(13/14)**3 + 30/14)

    def test_prefix_and_clock(self):
        bars = tape(48*255+24)
        full = levels(bars)
        for n in (0,47,48,48*28,48*199,48*200,48*200+1,48*236+47):
            part = levels(bars.iloc[:n])
            pd.testing.assert_frame_equal(part,full.loc[:n*STEP],check_exact=True)
        # Corrupt everything from the open at T and verify T still matches.
        n = 48*200
        bars.loc[n:,["o","h","l","c"]] = 9999.
        pd.testing.assert_frame_equal(levels(bars).loc[:n*STEP],full.loc[:n*STEP],check_exact=True)
        with self.assertRaises(ValueError):
            levels(bars.drop(8).reset_index(drop=True))

    def test_matches_sixth_round(self):
        bars = tape(48*300)
        start, end = 200*4*HOUR, 300*4*HOUR
        slots = {t:(0.,1.,"reported") for t in range(8*HOUR,end,8*HOUR)}
        previous = states6.states(bars, slots, start, end)
        current = levels(bars)
        np.testing.assert_array_equal(previous.adx14, current.loc[previous.t,"adx"])
        np.testing.assert_array_equal(current.rising.iloc[1:],current.adx.diff().iloc[1:]>0)
        self.assertTrue(current.rising.any() and not current.rising.all())


if __name__=="__main__":
    unittest.main()
