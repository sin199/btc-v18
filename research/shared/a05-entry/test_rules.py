import unittest
import numpy as np
import pandas as pd
from boundary import quote, price_limit, net_bp
from forecast import predict, load, estimate


class Rules(unittest.TestCase):
    def test_symmetry_before_cost(self):
        for s in (1,-1):
            a = quote(s,100,100+s,100-s,.5,0,0)
            self.assertEqual(a["bound"],100)
            self.assertFalse(a["accepted"])
            self.assertEqual(a["p_required"],.5)
            self.assertEqual(a["expected_bp"],0)

    def test_both_inequalities(self):
        for s in (1,-1):
            b = price_limit(s,100)
            self.assertAlmostEqual(net_bp(s,b,100),0)
            self.assertGreater(net_bp(s,b-.01*s,100),0)
            self.assertLess(net_bp(s,b+.01*s,100),0)
            self.assertGreater(s*(b-price_limit(s,100,10,5)),0)
            self.assertGreater(s*(100-b),0)

    def test_sensitivity(self):
        for s in (1,-1):
            q = lambda p: quote(s,100,100+2*s,100-s,p,0,0)
            self.assertAlmostEqual(q(.45)["bound"]-q(.40)["bound"],s*.15)
            self.assertAlmostEqual(q(.4)["expected_bp"],20.)

    def test_estimation_guard(self):
        self.assertIsNone(estimate(np.ones(30)))
        self.assertIsNone(estimate(np.arange(29)-10))
        for v in (0,-1,np.inf,np.nan):
            with self.assertRaises(ValueError):
                price_limit(1,v)
        for s, p, cost in [(0,.5,5),(1,1.1,5),(1,-.1,5),(1,.5,-1)]:
            with self.assertRaises(ValueError):
                quote(s,100,101,99,p,cost)

    def test_prefix(self):
        for k in ("bn","okx"):
            b, idx, s = load(k)
            full = predict(b[:,4],idx,s)
            for cut in (275*288,335*288):
                z = idx.searchsorted(cut)
                past = predict(b[:idx[z]+2,4],idx[:z+1],s[:z+1])
                pd.testing.assert_frame_equal(full.head(len(past)),past,check_exact=True)

    def test_new_quote_cannot_rewrite_old_bound(self):
        b, idx, s = load("bn")
        c = b[:,4].copy()
        original = predict(c,idx,s).iloc[-1]
        c[idx[-1]+1] *= 1.02
        changed = predict(c,idx,s).iloc[-1]
        self.assertEqual(original.Frozen_bound,changed.Frozen_bound)
        self.assertNotEqual(original.Response_bound,changed.Response_bound)


if __name__ == "__main__":
    unittest.main()
