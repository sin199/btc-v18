"""Deterministic checks for the two estimands and the paired time axis."""
import unittest

import numpy as np
import pandas as pd

from score5 import bootstrap, paired


def rows(index, pnl, sides, status):
    ret = np.asarray(pnl,dtype=float)
    return pd.DataFrame(dict(funded=ret,net=ret-1,gross=ret+13,funding=np.where(np.isfinite(ret),1.,np.nan),
                             side=sides,status=status),index=index)


class Comparison(unittest.TestCase):
    def test_same_quarter_and_side(self):
        index = pd.date_range("2022-03-29",periods=6,tz="UTC").asi8//1000000
        win = rows(index,[20,np.nan,6,np.nan,70,np.nan],[1,0,-1,0,1,0],
                   ["fill","skip","fill","skip","fill","skip"])
        all_trend = rows(index,[20,10,6,50,70,np.nan],[1,1,-1,1,1,1],
                         ["fill"]*5+["missing"])
        cells,daily,result = paired(win,all_trend)
        self.assertEqual(cells.selected.sum(),3)
        self.assertEqual(result["common"],5)
        np.testing.assert_allclose(daily.expected,[10,5,6,25,35,np.nan])
        self.assertEqual(result["gap_day_bp"],3.)
        self.assertEqual(result["gap_trade_bp"],5.)
        self.assertEqual(result["funding_gap_day_bp"],0.)

    def test_partial_last_block_and_empty_days(self):
        n = 63
        taken = np.arange(n)%9==0
        daily = pd.DataFrame(dict(pnl=taken*3.,taken=taken,gap=np.arange(n)-31.,common=True))
        trade,gap = list(bootstrap(daily))
        self.assertEqual((trade["lo"],trade["hi"]),(3.,3.))
        self.assertEqual(gap["estimate"],0.)
        rng = np.random.default_rng(2105)
        starts = rng.integers(n,size=(10000,3))
        sampled = ((starts[:,:,None]+np.arange(28))%n).reshape(10000,-1)[:,:n]
        means = (sampled-31.).mean(axis=1)
        np.testing.assert_allclose([gap["lo"],gap["hi"]],np.percentile(means,[.625,99.375]))

    def test_all_skip(self):
        n = 90
        daily = pd.DataFrame(dict(pnl=np.zeros(n),taken=False,gap=0.,common=True))
        trade,gap = list(bootstrap(daily))
        self.assertEqual(trade["valid"],0)
        self.assertTrue(np.isnan(trade["estimate"]))
        self.assertEqual((gap["valid"],gap["lo"],gap["hi"]),(10000,0.,0.))
