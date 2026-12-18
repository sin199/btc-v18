"""Synthetic day-end alignment, strict trend comparisons and prefix invariance."""
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import trend5

DAY = 86_400_000
T0 = 1_577_836_800_000


def candles(closes):
    c = np.repeat(np.asarray(closes,dtype=float),48)
    return pd.DataFrame(dict(t=T0+np.arange(len(c))*300_000, o=c, h=c+1, l=c-1, c=c, v=1.0))


class TrendTest(unittest.TestCase):
    def test_midnight_warmup_and_mirrors(self):
        for side in (1,-1):
            b = candles(1000+side*np.arange(240))
            x = trend5.signals(b)
            self.assertEqual(x.columns.tolist(),["trend","adx14","ema20","ema50","ema200",
                                                "di_plus","di_minus","close"])
            self.assertEqual(x.index.name,"t")
            self.assertTrue(x.index.is_unique and x.trend.dtype.kind=="i")
            np.testing.assert_array_equal(x.index,T0+np.arange(1,41)*DAY)
            np.testing.assert_array_equal(x.close,b.c.iloc[287::288])
            self.assertTrue(x.trend.iloc[:33].eq(0).all())
            self.assertTrue(x.trend.iloc[33:].eq(side).all())
            self.assertTrue(x.ema200.iloc[:33].isna().all())

    def test_expansion_does_not_override_trend(self):
        for side in (1,-1):
            close = 1000+side*np.arange(240)
            close[-1] -= 14*side
            b = candles(close)
            raw = trend5._regime.classify(b).iloc[-1]
            self.assertEqual((raw.regime,raw.bias),("expansion",-side))
            self.assertEqual(trend5.signals(b).trend.iat[-1],0)

    def test_strict_thresholds(self):
        b = candles(1000+np.arange(204))
        raw = trend5._regime.classify(b)
        for field,boundary in [("adx14",25.), ("ema20",b.c.iat[-1]),
                               ("ema50",raw.ema20.iat[-1]), ("ema200",raw.ema50.iat[-1]),
                               ("di_minus",raw.di_plus.iat[-1])]:
            with self.subTest(field=field):
                changed = raw.copy()
                changed.loc[changed.index[-1],field] = boundary
                with patch.object(trend5._regime,"classify",return_value=changed):
                    self.assertEqual(trend5.signals(b).trend.iat[-1],0)

    def test_incomplete_days_and_prefixes(self):
        b = candles(1000+np.random.default_rng(2105).normal(size=258).cumsum())
        full = trend5.signals(b)
        for length in (0,287,288,289,288*33,288*34,288*40+287,len(b)):
            pd.testing.assert_frame_equal(trend5.signals(b.iloc[:length]),full.iloc[:length//288],
                                          check_exact=True)

    def test_reject_missing_five_minute_row(self):
        b = candles(np.full(240,1000.))
        self.assertTrue(trend5.signals(b).trend.eq(0).all())
        with self.assertRaises(ValueError):
            trend5.signals(b.drop(index=10).reset_index(drop=True))


if __name__=="__main__":
    unittest.main()
