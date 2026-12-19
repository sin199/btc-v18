"""No market data required."""
import unittest
import numpy as np

from collect import F, START
from feed import aggregate, repair, feature_mask, N
from forecast import estimate, forecast, decide
from score import N as BLOCKS, weights, interval, settle, compare


class PayoffTests(unittest.TestCase):
    def test_nothing_imputed(self):
        row = ["0","100","102","98","101","10","1","100","1"]
        x = aggregate([row]*5)
        self.assertEqual(x[5],5)
        self.assertIsNone(aggregate([row]*4+[None]))
        self.assertIsNone(repair(None,x)[0])
        self.assertEqual(repair([],x)[1],"minutes")
        self.assertEqual(repair(["0","100","105","98","101"],x)[1],"price_conflict")

    def test_recent_bar_and_cutoff(self):
        bars = np.ones((N,7))
        bars[288] = np.nan
        self.assertTrue(feature_mask(bars)[0])
        self.assertFalse(feature_mask(bars)[1])
        bars[:15] = np.nan
        self.assertFalse(feature_mask(bars)[0])

    def test_fitted_components(self):
        rng = np.random.default_rng(18)
        x = rng.normal(size=(2016,15))
        g = rng.normal(size=2016)
        v = np.ones(len(g))
        p,u,d,s,_,sym,j,c = forecast(x,v,estimate(x,g,v)).T
        np.testing.assert_allclose(j,sym+s*(u-d)/2,atol=1e-12)
        np.testing.assert_allclose(c,14+7*s*j/1e4)

    def test_earliest_or_last(self):
        scores = np.array([[4,0,0],[5,2,0],[7,2,0],[9,0,1]],float)
        self.assertEqual(decide(scores,[4,2,2]),[0,1,3])
        scores[-1] = np.nan
        self.assertEqual(decide(scores,[4,2,2]),[0,1,-1])

    def test_price_and_fee(self):
        x = np.full((24,7),100.)
        x[6,3] = 101.
        _,_,g,n,p,_ = settle(x,START,1)
        self.assertEqual(g,100.)
        self.assertAlmostEqual(n,100-2.01*7)
        self.assertAlmostEqual(p,100-2.01*15)
        self.assertEqual(settle(x,START+F,1)[2],0)

    def test_blocks_and_rare_trades(self):
        w = weights(22081)
        self.assertTrue((w.sum(1)==168).all())
        d = np.ones(BLOCKS)
        self.assertEqual(interval(d,w),(1.,1.,10000))
        self.assertEqual(compare("plus",d,w,4032,49,d)[-1],"INSUFFICIENT")
        self.assertEqual(compare("plus",d,w,4032,51,-d)[-1],"FAIL")
        self.assertEqual(compare("plus",d,w,4032,51,d)[-1],"PASS")


if __name__=="__main__":
    unittest.main()
