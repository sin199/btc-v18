"""Boundary cases only. No synthetic example contributes to the research measurements."""
from unittest import TestCase
import numpy as np
import pandas as pd

from .source import M,DAY
from .features import candidate,shock
from .predict import walk
from .quotes import price,reconstruct,WIDTH
from .measurement import cash,crossing,pair,evaluate
from .coverage import lookup,count_in
from .inference import compare,calendar,ARMS


class TestChoice(TestCase):
    def test_exact_double_one_crossing(self):
        x = np.full(120,20)
        x[65],x[66],x[67] = 39,42,45
        self.assertEqual(shock(x,np.array([65,66,67])).tolist(),[False,True,False])

    def test_quiet_spot_and_alignment(self):
        p = np.tile([10000,10020,10000,10000,1,0,1],(120,1))
        s = p.copy()
        p[64,6] = 2
        s[63:,4] = 0
        a,stats = candidate(p,s)
        self.assertEqual(a.i.tolist(),[64])
        self.assertTrue(a.iloc[0].K and a.iloc[0].C and not a.iloc[0].V)
        p[64,1] += 1
        self.assertTrue(candidate(p,s)[0].empty)
        p[64,1] -= 1
        s[2,4] = 0
        self.assertTrue(candidate(p,s)[0].empty)
        self.assertEqual(stats["quiet_and_complete"],3)

    def test_strict_prior_tie_expiry_and_cooldown(self):
        prior = np.arange(100)*M
        # 48 ties fail and 47 ties pass. Exactly 120 days of history is retained.
        scores = np.r_[np.full(52,10),np.array([21]),np.full(47,30)]
        now = 120*DAY
        a,_ = walk(np.r_[prior,now],np.r_[scores,21],now,0)
        self.assertEqual(a[0][1:],(100,48,"rank"))
        a,_ = walk(np.r_[prior,now],np.r_[scores,22],now,0)
        self.assertEqual(a[0][1:],(100,47,"send"))
        a,_ = walk(np.r_[prior,now+M],np.r_[scores,22],now,0)
        self.assertEqual(a[0][1:],(99,47,"short_history"))
        b = 500*M
        times = np.r_[np.arange(200)*M,b,b+59*M,b+60*M,b+61*M]
        scores = np.r_[np.tile([1,-1],100),2,-3,-4,0]
        rows,release = walk(times,scores,b,0)
        self.assertEqual([r[-1] for r in rows],["send","cooldown","send","flat"])
        self.assertEqual(release,b+120*M)


class TestTrade(TestCase):
    def test_reconstruction_and_missing(self):
        a = np.zeros((2,60,14),np.int64)
        a[0,3,1:8] = 100,102,99,101,3,10,3
        a[0,23,1:8] = 101,104,100,102,8,30,2
        self.assertEqual(reconstruct(a).tolist(),[[100,104,99,102,51,11,5],[0]*7])

    def test_strict_receipt_and_first_passage(self):
        t = np.array([1701388800000]*7)
        lag = 180
        x = np.zeros((len(t),WIDTH,14),dtype=np.int64)
        def fill(i,k,v):
            x[i,k,:8] = t[i]+k*1000+999,v,v,v,v,1,0,1
        for i,k in enumerate([299,300,1799,1800,350,350,350]):
            fill(i,lag,10000)
            fill(i,lag+k,10020)
            fill(i,lag+1800,10030)
        fill(4,lag-1,9980)
        x[5,lag+350,3] = 9980
        x[6,lag,:] = 0
        fill(6,lag+10,10000)
        table = price(t,x,np.full(len(t),10000),lag)
        table = table.assign(window="primary",method="K",direction=1,used=1,flag=0,volume_at_t=1)
        scored = evaluate(table,"first")
        self.assertEqual(scored.early.tolist(),[False,True,True,False,False,False,False])
        self.assertEqual(scored.tie.tolist(),[False]*5+[True,False])
        self.assertEqual(scored.pre_move.tolist(),[False]*4+[True,False,False])
        self.assertEqual(scored.right.tolist(),[True]*6+[False])
        self.assertEqual(scored.missing.tolist(),[False]*6+[True])
        self.assertTrue(np.isnan(scored.net_bp.iloc[-1]))
        fill(6,lag+9,10000)
        self.assertEqual(price(t,x,np.full(len(t),10000),lag).entry.iloc[-1],10000)

    def test_aggressive_mirrors_sides(self):
        a = pd.DataFrame(dict(t=[100,100],window="primary",method="K",direction=[1,-1],
                              used=1,flag=0,lag=180,volume_at_t=0,wait_s=0,
                              entry_buy=103,entry_sell=99,entry_buy_ms=1000,entry_sell_ms=1001,
                              end_buy=101,end_sell=100,end_buy_ms=1801000,end_sell_ms=1801001))
        out = evaluate(a,"aggressive")
        self.assertEqual(out.entry.tolist(),[103,99])
        self.assertEqual(out.end.tolist(),[100,101])
        self.assertFalse(out.right.any())
        self.assertTrue(out.net_bp.lt(0).all())

    def test_settlement_cost_and_ties(self):
        a,b = np.array([10000]*6),np.array([11000]*6)
        d = np.array([1,-1,1,1,0,1])
        t = np.array([20,20,50,51,20,20])
        u = np.array([51,51,90,90,51,50])
        terms = (np.array([51]),np.array([50]),np.array([.25]))
        r = cash(a,b,t,u,d,terms)
        np.testing.assert_allclose(r["funding_bp"],[25,-25,25,0,np.nan,0])
        self.assertEqual(r["time_changed"].tolist(),[False,False,True,False,False,True])
        self.assertEqual(r["event_tied"].tolist(),[True,True,False,True,False,False])
        self.assertAlmostEqual(r["net_bp"][0],1000-25-7*2.1)
        self.assertAlmostEqual(r["stress_bp"][1],-1000+25-15*2.1)
        self.assertFalse(r["positive"][4])
        self.assertRaises(ValueError,crossing,np.array([5]),np.array([50]),np.array([True]),
                          np.array([10,30]),np.array([.1,.1]))

    def test_coherence_upper_bound(self):
        frames = []
        for lag,truth in [(180,[1,-1,-1,0]),(360,[1,-1,1,1])]:
            x = pd.DataFrame(dict(t=np.arange(4),return_side=truth,lag=lag,direction=1,method="K",
                                  window="primary",month="2024-01",flag=0,used=1,volume_at_t=0,
                                  wait_s=0,net_bp=0,early=False,pre_move=False,priced=True,missing=False))
            frames.append(x.assign(right=x.return_side==1,flat=x.return_side==0))
        result = pair(pd.concat(frames))
        self.assertEqual(result.max_right_sum.tolist(),[2,2,1,1])
        self.assertEqual(result[["both_right","correctable","conflict","flat_or_missing"]].sum().tolist(),
                         [1,1,1,1])


class TestCoverage(TestCase):
    def test_lead_edges_and_one_match(self):
        t = np.array([100,200,300,400])*M
        g = pd.DataFrame(dict(t=t,direction=[1,-1,1,-1]))
        touch = t+np.array([5*M,30*M,5*M-1,30*M+1])
        lo,hi = touch-30*M,touch-5*M
        self.assertEqual(lookup(g,lo,hi).tolist(),[1,-1,0,0])
        self.assertEqual(count_in(t,lo,hi).tolist(),[1,1,0,0])
        self.assertRaises(ValueError,lookup,pd.DataFrame(dict(t=[1,2],direction=[1,1])),lo,hi)

    def test_month_resampling_and_zero_denominator(self):
        data = []
        for name in ARMS:
            for i,month in enumerate(calendar("primary")):
                k = 18 if name=="K" else 9
                if name=="long":
                    k = 20 if i<15 else 0
                if name=="short":
                    k = 20 if i>=15 else 0
                data.append(dict(window="primary",month=month,method=name,n=20,longs=10,
                                 shorts=10,right_180=k,right_360=k,long_ok_180=k//2,
                                 long_ok_360=k//2,short_ok_180=k//2,short_ok_360=k//2,both_early=k))
        stats = pd.DataFrame(data)
        out,test = compare(stats)
        self.assertEqual(len(out),7)
        self.assertTrue(test["passed"])
        best = out[out.other=="best_simple"].iloc[0]
        self.assertAlmostEqual(best.delta,.4)
        self.assertLess(best.low,best.high)
        stats.loc[stats.method=="H",["n","right_180","right_360"]]=0
        out,test = compare(stats)
        self.assertFalse(test["passed"])
        self.assertEqual(out[out.other=="H"].undefined.iloc[0],20000)
