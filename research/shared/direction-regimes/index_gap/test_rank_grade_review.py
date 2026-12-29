"""Cross the scoring programs on deliberately asymmetric and incomplete fictitious data."""
import unittest
import numpy as np
import pandas as pd

from . import rank_grade as batch
from . import audit_rank_grade as single


class AuditFixtures(unittest.TestCase):
    def test_anomalies(self):
        grid=dict(delay=np.zeros(1440*2,dtype="u2"),price=np.full(1440*2,4200010,dtype="u4"),
                  suspect=np.zeros(1440*2,dtype="u1"))
        grid["delay"][400]=60000
        grid["price"][400]=0
        grid["delay"][701]=10000
        grid["delay"][702]=9999
        grid["price"][732]-=22
        grid["price"][1441]+=3333
        grid["suspect"][1441]=1
        delays=[400,370,671,702,1411,1441,1442]
        t=single.T0+(np.array(delays)-6)*60000
        day=np.array([False,True])
        r=pd.DataFrame(dict(t=t,side=[1,1,1,-1,1,-1,-1],fade60=[1,1,-1,1,0,-1,1]))
        events=[single.T0+1441*60000]
        fees=pd.DataFrame(dict(event_ms=events,mark=[41900.1],rate=[-.00015]))
        z=batch.score(r,360,grid,day,fees)
        for row in z.itertuples(index=False):
            a=single.scalar(grid,row.t,360,row.side,row.fade60,day,events,[-628.5015])
            for k,v in a.items():
                if v is None:
                    self.assertTrue(np.isnan(getattr(row,k)))
                else:
                    self.assertAlmostEqual(getattr(row,k),v,places=10)
        self.assertEqual(z.charged.tolist(),[0,0,0,0,1,0,0])
        self.assertEqual(z.right.tolist(),[0,0,0,1,1,1,0])
        self.assertEqual(z.missing.sum(),3)
        self.assertEqual(z.flat.sum(),1)
        self.assertEqual(z.day_mismatch.sum(),3)

    def test_two_bootstraps(self):
        rng=np.random.default_rng(221231)
        x=([dict(month=single.CAL[0],difference=1)]*3+[dict(month=single.CAL[4],difference=-1)]*2+
           [dict(month=single.CAL[12],difference=0)])
        draws=rng.integers(30,size=(20000,30))
        totals=np.zeros(30,dtype=int)
        change=totals.copy()
        totals[[0,4,12]]=[3,2,1]
        change[[0,4,12]]=[3,-2,0]
        g=batch.interval(totals,change,draws)
        rng=np.random.default_rng(221231)
        alt=single.bounds(x,np.stack([np.bincount(rng.choice(30,30),minlength=30) for _ in range(20000)]))
        self.assertEqual(g,alt)
        self.assertGreater(g["empty"],0)
