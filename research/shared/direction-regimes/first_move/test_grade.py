import unittest
import pandas as pd
import numpy as np
from .grade import measure,intervals,DIRECTIONS


class TestScoring(unittest.TestCase):
    def test_a_price_alone_does_not_resolve_the_first_move(self):
        f=pd.DataFrame(dict(t=np.arange(9),lag=180,entry=[100000]*5+[0,100000,100000,100000],
            end=[101000,99900,100010,99900,100000,0,100005,99999,99999],
            side=[1,1,0,-1,0,0,1,-1,-1],pre_sec=[-1]*7+[2,-1],hit_sec=[300,4,-1,1799,25,-1,1010,420,299],
            valid=[1]*5+[0]+[1]*3,full=[1]*5+[0]+[1]*3,carry_bp=0.))
        z=measure(f,np.array([1,1,1,-1,1,-1,0,-1,-1]))
        self.assertEqual(list(z.index[z.early]),[0,3])
        self.assertEqual(list(z.index[z.same]),[0,1,3,7,8])
        self.assertTrue(z.loc[2,'right'] and z.loc[2,'none'])
        self.assertTrue(z.loc[1,'reverse'] and z.loc[4,'tie'])
        self.assertTrue(z.loc[6,'abstain'] and z.loc[5,'no_entry'])
        self.assertAlmostEqual(z.loc[0,'net_bp'],100-7*2.01)

    def test_all_months_share_the_same_sample(self):
        raw=[dict(window='primary',panel='H',month=j,lag=d,model=k,same=(0 if j==1 or k!='J' else 1),
                  n=0 if j==1 else 2)
             for j in range(30) for k in DIRECTIONS for d in [180,360]]
        f=pd.DataFrame(raw)
        a=intervals(f)
        self.assertEqual(len(a),6)
        self.assertTrue(a[['delta','low','high']].eq(.5).all().all())
        f.loc[0,'n']+=1
        with self.assertRaises(ValueError):
            intervals(f)
