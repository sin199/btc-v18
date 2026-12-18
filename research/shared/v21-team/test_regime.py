"""Synthetic classification, chronology and prefix tests for the V21 regime module."""
import unittest

import numpy as np
import pandas as pd

from regime import classify


def make(close, width=1):
    c = np.repeat(np.asarray(close,dtype=float),48)
    return pd.DataFrame(dict(t=np.arange(len(c))*300000, o=c, h=c+width, l=c-width, c=c, v=1.0))


class RegimeTest(unittest.TestCase):
    def test_empty_warmup_and_trend_mirror(self):
        for sign in (1,-1):
            bars = make(500+sign*np.arange(200))
            for rows in (0,47):
                self.assertTrue(classify(bars.iloc[:rows]).empty)
            x = classify(bars)
            self.assertEqual(list(x.index),list(range(47,len(bars),48)))
            self.assertTrue((x.regime.iloc[:-1]=="warmup").all())
            self.assertTrue((x.bias.iloc[:-1]==0).all())
            self.assertEqual((x.regime.iat[-1],x.bias.iat[-1]),("trend",sign))
            self.assertEqual(x.adx14.iat[-1],100)
            self.assertEqual(x.tr_ratio.iat[-1],1)

    def test_extreme_and_threshold(self):
        for sign in (1,-1):
            c = 500+sign*np.arange(200)
            # Prior TR is 2. Current TR of 3 is exactly 1.5 times that reference.
            c[-1] += sign
            bars = make(c)
            end = classify(bars).iloc[-1]
            self.assertEqual(end.tr_ratio,1.5)
            self.assertEqual((end.regime,end.bias),("expansion",sign))
            # An intrabar wick in the prior day makes this close a tie, not a breakout.
            bars.loc[len(bars)-96, "h" if sign==1 else "l"] = c[-1]
            bars.loc[len(bars)-48, "l" if sign==1 else "h"] -= 4*sign
            tied = classify(bars).iloc[-1]
            self.assertGreater(tied.tr_ratio,1.5)
            self.assertEqual(tied.prior_high if sign==1 else tied.prior_low,c[-1])
            self.assertNotEqual(tied.regime,"expansion")

    def test_flat_and_zero_volume(self):
        bars = make(np.full(205,100.),width=0)
        bars["v"] = 0
        row = classify(bars).iloc[-1]
        self.assertEqual((row.regime,row.bias,row.adx14),("range",0,0))
        self.assertTrue(np.isnan(row.tr_ratio))

    def test_prefix(self):
        rng = np.random.default_rng(2103)
        bars = make(1000+rng.normal(size=301).cumsum())
        full = classify(bars)
        for n in (1,48,480,48*199,48*200+47,48*244+1,len(bars)-1):
            expected = full[full.index<n]
            pd.testing.assert_frame_equal(classify(bars.iloc[:n]),expected,check_exact=True)

    def test_invalid_grid(self):
        bars = make([1,2],width=.1)
        bars.loc[23,"t"] += 1
        with self.assertRaises(ValueError):
            classify(bars)


if __name__=="__main__":
    unittest.main()
