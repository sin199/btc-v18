"""Scoring tests on deliberately fabricated prices, independent of the NY forecasts."""
import unittest

import numpy as np
import pandas as pd

from .measure import values, summary, joint, late_review
from .comparison import weight, interval


def fake():
    rows = []
    for j,side in enumerate([1,-1,1]):
        t = 1701463740000+86400000*j
        for name in ["W","R"]:
            for lag in ([180,360,390] if name=="W" else [390]):
                x,y = 100000,100000+side*100
                direction = side if name=="W" else -side
                v = dict(window="primary",method=name,clock="15:50",d=direction,issued=True,
                         t=t,lag=lag,flag=0,gap_path=0,pre_sec=55 if j==1 else -1,
                         hit_sec=300 if j<2 else -1,first_side=side if j<2 else 0,
                         refresh_pre_sec=4 if j==0 and lag==390 else -1)
                for field,price,n in [("entry",x,lag),("end",y,lag+1800)]:
                    for suffix,skew in [("",0),("_buy",10),("_sell",-10)]:
                        v[field+suffix] = price+skew
                        v[field+suffix+"_ms"] = t+1000*n+1
                rows.append(v)
    return pd.DataFrame(rows)


class Marking(unittest.TestCase):
    def test_true_direction_can_lose(self):
        first,aggressive = values(fake())
        g = first[(first.method=="W")&(first.lag==180)]
        self.assertEqual(int(g.right.sum()),3)
        self.assertEqual(int(g.positive.sum()),0)
        self.assertEqual(int(g.lead.sum()),1)
        self.assertEqual(int(g.no_touch.sum()),1)
        np.testing.assert_allclose(g.net_bp,[-4.007,-3.993,-4.007],atol=1e-10)
        self.assertTrue((aggressive[aggressive.method=="W"].net_bp<-5).all())

    def test_multiple_denominators(self):
        first,_ = values(fake())
        s = summary(first)
        r = s[(s.method=="W")&(s.group=="all")&(s.lag==360)].iloc[0]
        self.assertEqual(r.conditional,1)
        self.assertEqual(r.touch_per_signal,2/3)
        self.assertEqual(r.lead_per_signal,1/3)
        self.assertEqual(r.accuracy,1)
        mo,total = joint(first)
        self.assertEqual(mo.both_right.sum(),3)
        self.assertEqual(total[total.group=="all"].joint_possible.sum(),1)

    def test_same_prices_for_refresh(self):
        first,_ = values(fake())
        _,tot = late_review(first)
        self.assertEqual(tot.broke.sum(),3)
        self.assertEqual(tot.fixed.sum(),0)
        self.assertEqual(tot.changed.sum(),3)
        self.assertEqual(tot.old_only_lead.sum(),1)
        self.assertEqual(tot.W_reset_lead.sum(),1)

    def test_flat_missing_and_silent(self):
        frame = fake()
        frame.loc[0,"end"] = frame.loc[0,"entry"]
        frame.loc[4,["entry","entry_ms","first_side","end","end_ms"]] = 0
        frame.loc[4,"hit_sec"] = -1
        frame.loc[8,["d","issued"]] = [0,False]
        first,_ = values(frame)
        a = summary(first)
        r = a[(a.group=="all")&(a.method=="W")&(a.lag==180)].iloc[0]
        self.assertEqual((r.n,r.sent,r.right,r.flat,r.missing,r.decisive),(3,2,0,1,1,1))
        self.assertEqual(r.conditional,1)
        self.assertEqual(r.touch_per_signal,0.5)

    def test_bootstrap_preserves_month_counts(self):
        for k in [6,30]:
            w = weight(k)
            self.assertTrue(np.all(w.sum(axis=1)==k))
            self.assertEqual(len(w),20000)
        r = interval(0,np.arange(21))
        self.assertAlmostEqual(r["low"],0.5)
        self.assertAlmostEqual(r["high"],19.5)


if __name__=="__main__":
    unittest.main()
