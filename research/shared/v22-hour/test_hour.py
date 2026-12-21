"""Entirely synthetic checks, with neither exchange nor account access."""
import unittest
from pathlib import Path
import sys
import numpy as np

from collect import WINDOWS
from freeze import availability, decide, run_model
from market import Bar, decode, hour, reconcile
from score import ratios, sample_weights, score_call

GOOD = Bar((100.,101.,99.,100.), 1.,100.)
ZERO = Bar(GOOD.px,0.,0.)
QUOTE = Bar(GOOD.px)


class Validation(unittest.TestCase):
    def test_unconfirmed_and_bad_quantity(self):
        self.assertIsNone(decode(["0","1","1","1","1","0"],False))
        mixed = decode(["0","1","1","1","1","0","1","1","1"],True)
        self.assertIsNone(mixed.btc)
        self.assertEqual(hour([None]*12,[GOOD]*59+[mixed],GOOD)[2],"minute_gap")

    def test_recovery_checks_trade_and_rollups(self):
        part = [GOOD]*11+[None]
        self.assertEqual(hour(part,[GOOD]*58+[ZERO,ZERO],GOOD),(None,GOOD.px,"agree_1m"))
        self.assertIsNone(hour(part,[ZERO]*60,GOOD)[1])
        self.assertIsNone(hour(part,[GOOD]*59+[None],GOOD)[1])
        self.assertIsNone(hour(part,[GOOD]*60,Bar(GOOD.px,1.,110.))[1])
        bad = Bar((100.,101.1,99.,100.),1.,100.)
        self.assertEqual(hour(part,[GOOD]*60,bad)[2],"conflict_1m")
        self.assertEqual(hour([GOOD]*12,[GOOD]*60,bad)[2],"conflict_5m")

    def test_no_fill_on_bad_prices(self):
        other = Bar((100.,105.,99.,101.),1.,100.)
        swap, minute, gaps = reconcile([GOOD,GOOD],[GOOD]*4+[ZERO]+[GOOD]*4+[other])
        self.assertEqual(gaps,[1])
        self.assertIsNone(swap[1])
        self.assertEqual(minute[4:],[None]*6)

    def test_prefix_gate(self):
        i = 21*288+4
        swaps = [GOOD]*(i+50)
        quotes = [QUOTE]*len(swaps)
        hs = [GOOD.px]*(len(swaps)//12)
        def ok():
            return availability(swaps,quotes,quotes,hs,np.array([i]))[0][0]
        self.assertTrue(ok())
        hs[(i+1)//12] = None  # unfinished hour
        swaps[i+1] = None
        self.assertTrue(ok())
        hs[(i+1)//12-151] = None  # last raw call before the hour
        self.assertFalse(ok())
        swaps[i+1] = GOOD
        self.assertTrue(availability(swaps,quotes,quotes,hs,np.array([i+1]))[0][0])
        hs[(i+1)//12-151] = GOOD.px
        swaps[i-150] = None
        self.assertFalse(ok())
        swaps[i-150] = GOOD
        swaps[i-288*20-6] = None
        self.assertFalse(ok())

    def test_clocks_costs_and_resampling(self):
        w = WINDOWS[0]
        candles = [GOOD]*(21*1440+62)
        candles[-32] = Bar((100.,105.,99.,101.),1.,100.)
        x = score_call(w.start,1,1,0,candles,w)
        self.assertEqual(x[8:12],(1,0,0,1))
        self.assertAlmostEqual(x[-2],100-7*2.01)
        self.assertTrue((sample_weights(54,22072).sum(1)==54).all())
        got = ratios(np.array([[2,3,2,0,0,3,-15.]]))
        np.testing.assert_allclose(got,[[1.,-1.,3.]])

    def test_coverage_thresholds(self):
        row = dict(H=9900,R=9800,grid=10000,common=9800,changed=0,masked_changed=0,
                   different_sigma=0,conflict_rejected=9800,gained=100)
        self.assertEqual(decide({"E":row})["H"],"PASS")
        self.assertEqual(decide({"E":dict(row,H=9899)})["H"],"FAIL")
        self.assertEqual(decide({"E":dict(row,changed=1)})["H"],"FAIL")
        self.assertEqual(decide({"E":dict(row,H=9999,R=9999)})["H"],"INSUFFICIENT")

    def test_real_model_on_synthetic_mask(self):
        if len(sys.argv)!=2:
            self.skipTest("pass the pinned history path")
        w = WINDOWS[0]
        n = 21*288+60
        ix = np.arange(21*288-1,n)
        h = [GOOD.px]*(n//12)
        quotes = dict(mark=[QUOTE]*n,index=[QUOTE]*n)
        full = [GOOD]*n
        a = run_model(w,Path(sys.argv[1]),full,quotes,[h],[np.ones(len(ix),bool)],ix)[0]
        j = 21*24-84
        full[j*12:j*12+12] = [None]*12
        r = h[:]
        r[j] = None
        flags = [availability(full,quotes["index"],quotes["mark"],x,ix)[0] for x in (r,h)]
        b,c = run_model(w,Path(sys.argv[1]),full,quotes,[r,h],flags,ix)
        self.assertEqual(a,c)
        self.assertTrue(all(x is None for x in b))


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
