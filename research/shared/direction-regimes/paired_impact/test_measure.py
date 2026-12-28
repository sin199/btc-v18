"""Small constructions exercise direction-only metrics, abstention and boundary conventions."""
import itertools
import unittest
import numpy as np
import pandas as pd
from onset_clock.measurement import cash
from .grade import max_subset, points, METHODS
from .coverage import match, aggregate, M


class Measurement(unittest.TestCase):
    def test_subset_all_small_populations(self):
        for pop in itertools.product(range(4),repeat=4):
            a,b,c,x = pop
            exact = {}
            for u,v,w,y in itertools.product(*(range(n+1) for n in pop)):
                k = u+v+w+y
                exact[k] = max(exact.get(k,0),u+min(v,w))
            for k,value in exact.items():
                self.assertEqual(value,max_subset(a,b,c,k))

    def test_inclusive_touch(self):
        t = 3600000
        ref = pd.DataFrame(dict(window=["primary"],side=[1],touch=[t]))
        def issue(d):
            ts = t-180000-d
            f = pd.DataFrame([{k:1 for k in METHODS}],index=[ts])
            f["G"] = 0
            states = pd.DataFrame(dict(t=[ts],reason=["send"]))
            return match(ref,f,states,"K",180,0)
        for d in (5*M,30*M):
            ans = issue(d)
            self.assertEqual(1,ans.X.iloc[0])
        for d in (5*M-1,30*M+1):
            self.assertEqual("no_candidate",issue(d).cause.iloc[0])

    def test_denials_and_opposite(self):
        touch = np.arange(1,6)*3600000
        ref = pd.DataFrame(dict(window="primary",side=[1,-1,1,-1,1],touch=touch))
        t = touch-600000
        states = pd.DataFrame(dict(t=t[:4],reason=["send","send","rank","cooldown"]))
        f = pd.DataFrame([{k:1 for k in METHODS}]*2,index=t[:2])
        f["G"] = [0,1]
        g = match(ref,f,states,"K",180,0)
        rows = [r for r in aggregate(g) if r["group"]=="all" and r["method"]=="G"]
        self.assertEqual([rows[0][s] for s in ("no_candidate","rank","cooldown","gate_skip",
                         "opposite","aligned","absent","lost")],[1,1,1,1,1,0,4,1])

    def test_settlement_uses_open_left_and_closed_right(self):
        a = np.array([10,9,10,9])
        b = a+1
        d = np.array([1,1,-1,-1])
        x = np.full(4,10000)
        events = (np.array([10]),np.array([9]),np.array([.1]))
        r = cash(x,x,a,b,d,events)
        np.testing.assert_array_equal(r["event_tied"],[1]*4)
        np.testing.assert_array_equal(r["funded"],[0,1,0,1])
        np.testing.assert_allclose(r["net_bp"],[-14,-24,-14,-4])
        np.testing.assert_allclose(r["stress_bp"],[-30,-40,-30,-20])

    def test_early_requires_every_condition(self):
        q = pd.DataFrame(dict(d=[1]*7+[-1,0],end=[101]*5+[100,0,99,101],
            pre_sec=[-1,0,-1,-1,-1,-1,-1,-1,-1],hit_sec=[300,320,299,1800,490,490,490,1799,300],
            first_side=[1,1,1,1,0,1,1,-1,1],entry=100,entry_ms=100,end_ms=1800100,t=0,
            clock="K",window="primary",method="X",lag=180,issued=True,flag=0,gap_path=0))
        r = points(q,"first")
        self.assertEqual(list(r.early),[1,0,0,0,0,0,0,1,0])
        self.assertEqual((r.right.sum(),r.flat.sum(),r.missing.sum(),r.priced.sum()),(6,1,1,7))

    def test_aggressive_both_sides(self):
        q = pd.DataFrame(dict(d=[1,-1,0],entry_buy=102,entry_sell=98,end_buy=103,end_sell=97,
            entry_buy_ms=42,entry_sell_ms=45,end_buy_ms=1800050,end_sell_ms=1800021,t=0,
            clock="K",window="primary",method="X",lag=180,issued=True,flag=0,gap_path=0))
        r = points(q,"aggressive")
        self.assertEqual(list(r.entry),[102,98,0])
        self.assertEqual(list(r.end),[97,103,0])
        self.assertEqual(r.right.sum(),0)


if __name__=="__main__":
    unittest.main()
