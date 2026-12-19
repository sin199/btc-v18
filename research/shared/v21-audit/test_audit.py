"""Test boundary handling without looking up prices in a published result table."""
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import audit
import rebuild


class AuditChecks(unittest.TestCase):
    def test_midnight_does_not_open_or_supply_prior(self):
        signs = np.array([1,1,1,0,1,1])
        with patch.dict(rebuild.PERIODS, {'dummy':(0, 2*rebuild.DAY)}), \
                patch.object(rebuild, 'directions', return_value=(signs, signs)):
            grid = rebuild.decisions({'bn':(), 'by':()}, 'dummy')
        self.assertEqual(grid.enter.tolist(), [False,False,True,False,False,True])
        self.assertEqual(grid.prior.tolist(), [0,0,1,0,0,1])

    def test_stop_uses_prior_candle_and_worse_gap(self):
        bars = [[100,102,99.1,101.9,5], [101,102,100,101,7]]
        self.assertEqual(rebuild.stopped(np.array(bars), 1, 25, False), (25,96))
        self.assertEqual(rebuild.stopped(np.array(bars), 1, 25, True), (rebuild.pnl(100,101,1),2))
        bars = [[100,100.9,98,98.2,3],[101,102,98,100,1]]
        self.assertEqual(rebuild.stopped(np.array(bars), -1, 0, True), (rebuild.pnl(100,101,-1),2))

    def test_constant_price_cost(self):
        for side in [-1,1]:
            self.assertAlmostEqual(rebuild.pnl(123,123,side),-14)
            self.assertAlmostEqual(rebuild.pnl(123,123,side,4,10,5),-26)

    def test_missing_quote_and_strict_win(self):
        frame = pd.DataFrame(dict(t=[0,1,2,3,4], m30=[-3,0,np.nan,5,-1],
                                  m30_gross=[2,5,np.nan,10,4]))
        s = audit.stats(frame, 'm30')
        self.assertEqual((s['n'],s['missing'],s['wins'],s['right']), (4,1,1,4))
        self.assertEqual(s['max_drawdown'],3)

    def test_original_expiry_includes_funding_short_windows_do_not(self):
        bars = pd.DataFrame(dict(t=np.arange(96)*rebuild.STEP, o=100., h=100., l=100., c=100., v=1))
        bars.loc[5,'c'] = bars.loc[5,'h'] = 100.3
        bars.loc[11,'v'] = 0
        bars.loc[0,'o'] = 999  # T open must never be used
        bars.t += rebuild.SLOT
        grid = pd.DataFrame([dict(t=rebuild.SLOT, side=1, prior=1, episode=0, chosen=True, enter=True)])
        result = next(rebuild.reprice('bn',bars,{2*rebuild.SLOT:(0.001,100,'x')},grid,'test'))
        self.assertAlmostEqual(result['net'],-24)
        self.assertAlmostEqual(result['m30'],rebuild.pnl(100,100.3,1))
        self.assertTrue(np.isnan(result['m60']))

    def test_bootstrap_keeps_two_slots_together_and_truncates_last_block(self):
        n, block, seed, reps = 37, 8, 19, 150
        days = np.array([0,0,1,7,18,22,36])
        values = np.array([8, -1, 2, 6, -7, 9, 13])
        x = pd.DataFrame(dict(t=days*audit.DAY + np.where(np.arange(len(days))==0,1,2)*rebuild.SLOT,
                              net=values, stress=values-16, fixed=values, trail=values))
        with patch.object(audit,'START',0), patch.object(audit,'END',n*audit.DAY):
            ci = audit.intervals(x,seed,reps,block)[0]
        starts = np.random.default_rng(seed).integers(0,n,size=(reps,5))
        estimates = []
        for seq in starts:
            ids = (seq[:,None]+np.arange(block)).ravel()[:n] % n
            weights = np.bincount(ids,minlength=n)[days]
            if weights.sum():
                estimates.append(np.average(values, weights=weights))
        self.assertEqual(ci['valid'],len(estimates))
        np.testing.assert_allclose([ci['low'],ci['high']],np.quantile(estimates,[.025,.975]))


if __name__=='__main__':
    unittest.main()
