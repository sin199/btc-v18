"""Tests for chronological scoring and missing observations. These are synthetic paths."""
import unittest
import numpy as np
import pandas as pd
from .audit_market import proxy
from .audit_learn import target
from .learn import first_goal
from .evaluate import mark,summarize,calendar,paired,totals
from .waves import match


class CheckResult(unittest.TestCase):
    def scenario(self):
        t = 1740000000000+np.arange(6)*3600000
        d = np.array([1,-1,1,-1,1,1])
        parts = []
        for k in (180,360):
            x = np.array([100000,100000,100000,100000,0,100000])
            y = np.array([100010,99999,99999,100000,0,0])
            data = dict(t=t,lag=k,d=d,clock="K",method="S",window="primary",issued=True,
                  flag=0,gap_path=0,entry=x,entry_ms=(t+k*1000)*(x>0),
                  end=y,end_ms=(t+(k+1800)*1000)*(y>0),pre_sec=[-1,-1,-1,8,-1,-1],
                  hit_sec=[299,300,1799,301,-1,720],first_side=[-1,-1,1,0,0,1])
            parts.append(pd.DataFrame(data))
        return mark(pd.concat(parts,ignore_index=True))

    def test_path_and_unsuccessful_end(self):
        z = self.scenario()
        r = summarize(z).query("group=='all' and lag==180").iloc[0]
        self.assertEqual((r.n,r.right,r.decisive,r.first_correct,r.first_opposite),(6,2,4,3,1))
        self.assertEqual((r.tie,r.missing,r.no_entry,r.no_touch,r.flat),(1,2,1,0,1))
        self.assertEqual((r.lead,r.early,r.right_after_opposite,r.lead_then_wrong),(3,1,1,1))
        self.assertEqual((r.first_per_signal,r.first_given_touch),(.5,.75))
        self.assertTrue(z[z.missing].net_bp.isna().all())

    def test_inactive_months(self):
        z = self.scenario()
        groups = calendar(paired(z))
        numbers = totals(groups).query("method=='S' and window=='primary'").iloc[0]
        self.assertEqual((numbers.n,numbers.both_lead,numbers.both_early,numbers["empty"]),(6,3,1,29))
        self.assertTrue(groups[groups.n==0].net_bp_360.isna().all())

    def test_minute_first_side_implementations(self):
        rng = np.random.default_rng(44)
        price = rng.integers(990000,1010000,3800,dtype=np.int64)
        bars = np.ones((len(price),7),np.int64)
        bars[:,:4] = np.repeat(price[::38],38)[:,None]
        bars[:,1] += rng.integers(0,2300,len(bars))
        bars[:,2] -= rng.integers(0,2300,len(bars))
        t = np.arange(1,len(price),38)
        direct = target(bars,t)
        for j,k in enumerate((3,6)):
            slow = [proxy(bars[i-1:i+37],k)[2] for i in t]
            np.testing.assert_array_equal(first_goal(bars,t,k),slow)
            np.testing.assert_array_equal(direct[:,j],slow)

    def test_wave_edges_inclusive(self):
        t = np.array([60000000],np.int64)
        for k in (180,360):
            for edge in (0,59):
                for dt,expected in [(299999,0),(300000,1),(1800000,1),(1800001,0)]:
                    touch = t+(k-edge)*1000+dt
                    _,d = match(touch,t,np.ones(1,int),k,edge)
                    self.assertEqual(d[0],expected)
