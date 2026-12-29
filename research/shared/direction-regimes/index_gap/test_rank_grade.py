"""Exercise eligibility, sign, cost, retained zero months and paired weighting without market data."""
import unittest
import numpy as np
import pandas as pd

from .rank_grade import score,interval,make_pairs,stages,ORIGIN,M


class RankGrade(unittest.TestCase):
    def setUp(self):
        self.first=ORIGIN+3*M
        k=np.array([0,60,100,180,220])
        self.roster=pd.DataFrame(dict(t=ORIGIN+k*M,window="primary",side=[1,1,-1,-1,1],
            month="2023-12",clocks="C",block=ORIGIN,passed=[0,1,0,1,1],local=[0,1,0,0,0],
            merged=0,Z=0,control=[0,ORIGIN,0,ORIGIN+100*M,0],fade60=[-1,1,0,1,1],
            status=["rejected","matched","rejected","matched","too_old"]))
        self.grid=dict(delay=np.zeros(300,dtype=np.uint16),price=np.full(300,10000,dtype=np.uint32),
                       suspect=np.zeros(300,dtype=np.uint8))
        self.grid["price"][k+33]=[9876,10001,10000,9999,12345]
        self.grid["delay"][253]=10000
        self.grid["suspect"][183]=1
        self.fees=pd.DataFrame(dict(event_ms=[self.first,self.first+90*M],rate=[.001,.001],mark=[100,100]))

    def table(self):
        return score(self.roster,180,self.grid,np.array([False]),self.fees)

    def test_unsigned_short_and_cost_boundary(self):
        s=self.table()
        self.assertEqual(s.right.tolist(),[0,1,0,1,0])
        self.assertEqual(s.fade_right.tolist(),[1,1,0,0,0])
        self.assertEqual(s.flat.tolist(),[0,0,1,0,0])
        self.assertEqual(s.charged.tolist(),[0,1,0,0,0])
        self.assertEqual(s.suspect.tolist(),[0,0,0,1,0])
        self.assertAlmostEqual(s.net.iloc[1],1-10-7*2.0001)
        self.assertAlmostEqual(s.stress.iloc[3],1-15*1.9999)
        self.assertTrue(np.isnan(s.net.iloc[4]) and np.isnan(s.fade_net.iloc[2]))
        self.assertEqual(s.missing.sum(),1)

    def test_comparability(self):
        table=self.table()
        p=make_pairs(table)
        self.assertEqual(p.gap_minutes.tolist(),[60,80])
        self.assertEqual(p.difference.tolist(),[1,1])
        table.loc[2,"clocks"]="V"
        with self.assertRaises(ValueError):
            make_pairs(table)

    def test_all_months(self):
        z,m=stages(self.table(),180)
        self.assertEqual(len(m),36*9*3)
        self.assertEqual(m.query("stage=='controls' and side=='all'").n.sum(),2)
        self.assertEqual(z.query("stage=='unmatched' and side=='all'").missing.sum(),1)
        self.assertTrue(m.query("window=='recent'").right_rate.isna().all())

    def test_resample_counts_not_monthly_rates(self):
        x=interval(np.array([0,1,3]),np.array([0,1,-1]),np.array([[0,0,0],[1,2,2]]))
        self.assertEqual(x,dict(lo=-1/7,hi=-1/7,resamples=1,empty=1))
