from unittest import TestCase
import numpy as np
import pandas as pd
from tape.score import cover, correctness, measures, metrics, intervals, MODELS
from tape.prices import passage, charge
from market import START, MIN


class TestQuotes(TestCase):
    def test_first_second_and_tie(self):
        v=np.zeros((4,1800,8),dtype='int64')
        for i,s in enumerate([299,300,1799]):
            v[i,s,:4]=[1,10000,10020,9980 if i==2 else 9990]
        v[1,301,:4]=[1,10000,10050,9931]
        x,y=passage(np.full(4,10000),v)
        np.testing.assert_array_equal(x,[299,300,1799,-1])
        np.testing.assert_array_equal(y,[1,1,0,0])

    def test_strict_direction(self):
        out=correctness(np.array([1,1,-1,-1,0]),np.array([100,0,100,100,100]),
                        np.array([100,110,0,99,110]))
        self.assertEqual(out.tolist(),[False,False,False,True,False])

    def test_path_partition_and_cost(self):
        f=pd.DataFrame({'entry':10000,'end':[10050]*7+[9990,10050,10050],
            'full':[0]+[1]*9,'valid':1,'pre_sec':[-1,0]+[-1]*8,
            'hit_sec':[500,500,299,300,-1,400,500,500,300,300],
            'side':[1,1,1,1,0,0,-1,1,1,-1],'carry_bp':.25})
        s=np.array([1]*8+[0,-1])
        out=measures(f,s)
        self.assertEqual(np.flatnonzero(out['early']).tolist(),[3])
        m=metrics(out,np.ones(10,dtype=bool))
        for name in ('pre','untouched','too_fast','ambiguous','early','opposite','unscored'):
            self.assertEqual(m[name],1)
        self.assertEqual(m['unknown'],2)
        self.assertEqual(m['lost'],2)
        self.assertAlmostEqual(out['net_bp'][3],50-.25-7*2.005)
        self.assertAlmostEqual(out['net_bp'][9],-50+.25-7*2.005)
        self.assertTrue(np.isnan(out['net_bp'][8]))

    def test_funding_last_complete_mark(self):
        t=np.array([START+450*MIN,START+480*MIN])
        mark=np.column_stack([np.arange(600)*MIN+START,np.full(600,100.)])
        mark[479,1]=111.
        fee=np.array([[START,0],[START+480*MIN,.001]])
        events,cost=charge(fee,mark,t,150,np.array([10000,10000]))
        np.testing.assert_array_equal(events,[1,0])
        np.testing.assert_allclose(cost,[11.1,0])

    def test_wave_edges_and_shift(self):
        t=np.array([1_000_000])
        waves=pd.DataFrame({'touch':t[0]+150000+np.array([299999,300000,1_800_000,1_800_001])})
        self.assertEqual(cover(t,np.array([-1]),waves,150,0).tolist(),[0,-1,-1,0])
        self.assertEqual(cover(t,np.array([-1]),waves,150,59).tolist(),[-1,-1,0,0])
        self.assertFalse(cover(t,np.array([0]),waves,150,0).any())

    def test_strongest_reselected(self):
        rows=[]
        for d in (150,330):
            for k in MODELS:
                for j in range(24):
                    n=27+int(j<17)
                    hit={'F':14,'C':13,'G':n if j%2 else 0,'up':n if j%2==0 else 0}.get(k,0)
                    rows.append(dict(sample='test24',key=k,month=j,n=n,right=hit,lag=d))
        m=intervals(pd.DataFrame(rows))
        self.assertTrue(m[1]['low']<0)
        self.assertAlmostEqual(m[0]['delta'],24/665)
        self.assertAlmostEqual(m[1]['delta'],3/665)
