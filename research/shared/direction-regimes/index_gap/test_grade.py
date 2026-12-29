import unittest
import numpy as np
import pandas as pd
from .grade import costs,score
from .compare import ratios
from .paths import first


class Evaluation(unittest.TestCase):
    def fee(self):
        return pd.DataFrame(dict(event_ms=[1000,5000,9000],mark=[100.,110.,110.],rate=[.001,.002,-.003]))

    def test_fee_boundary(self):
        g=costs(np.full(4,10000),np.full(4,10000),np.array([1,1000,4500,8000]),
                np.array([1000,4500,7500,9800]),np.array([1,1,-1,1]),self.fee())
        np.testing.assert_allclose(g["funding"],[10,0,-22,-33])
        np.testing.assert_allclose(g["net"],[-24,-14,8,19])

    def test_both_notional_costs(self):
        g=costs(np.array([10000,10000]),np.array([11000,9000]),np.array([1001,1001]),
                np.array([2000,2000]),np.array([1,-1]),self.fee())
        np.testing.assert_allclose(g["gross"],[1000,1000])
        np.testing.assert_allclose(g["net"],[985.3,986.7])
        np.testing.assert_allclose(g["stress"],[968.5,971.5])

    def test_no_fake_pnl(self):
        g=costs(np.array([0,10000]),np.array([11000,9000]),np.array([0,1001]),
                np.array([2000,2000]),np.array([1,0]),self.fee())
        self.assertTrue(np.isnan(g["net"]).all())

    def test_ambiguous_minute(self):
        p=np.full((3,4),10000)
        p[2,1:3]=[10020,9980]
        self.assertEqual(first(p,0,3,10000),(2,0))

    def test_clock_after_five_minutes(self):
        x=pd.DataFrame(dict(hit_sec=[300,299,1799,1800,300,500,-1,5],first_side=[1,1,1,-1,1,-1,0,0],
                            pre_sec=[-1,-1,-1,-1,1,-1,-1,-1],d=[1,1,1,-1,1,-1,1,1],
                            entry=10000,end=9900,window="primary",method="X",t=0,lag=180,entry_ms=1300,
                            end_ms=2000,flag=0))
        for f in ("entry","end"):
            for kind in ("_buy","_sell"):
                x[f+kind]=x[f]
                x[f+kind+"_ms"]=x[f+"_ms"]
        r=score(x,self.fee())
        self.assertEqual(r.lead.tolist(),[1,0,1,0,0,1,0,0])
        self.assertEqual(int(r.joint.sum()),2)
        self.assertEqual(int(r.no_hit.sum()),1)
        self.assertEqual(int(r.tie.sum()),1)

    def test_zero_month(self):
        z=ratios(np.array([[1,2],[0,3]]),np.array([3,0]),np.array([8,0]))
        self.assertEqual(z[0],.375)
        self.assertTrue(np.isnan(z[1]))
