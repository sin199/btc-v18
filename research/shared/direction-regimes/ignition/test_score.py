import unittest
import pandas as pd
from .score import paired,summary,outcome


class Observations(unittest.TestCase):
    def test_launch_requires_one_shared_direction(self):
        f=pd.DataFrame(dict(t=range(9),direction=[1,1,-1,1,1,1,1,1,1],
             entry=[100]*9,end=[101,101,101,99,101,101,101,101,101],first_side=[1]*9,
             hit_sec=[300]*9,pre_sec=[-1]*9))
        g=f.copy()
        g.loc[1,'hit_sec']=299
        g.loc[4,'pre_sec']=100
        g.loc[5,['first_side','end']]=[-1,99]
        g.loc[6,'first_side']=0
        g.loc[7,'hit_sec']=1800
        g.loc[8,'entry']=0
        result=paired(f,g)
        self.assertEqual(result['activity'].sum(),6)
        self.assertEqual(result['launch'].sum(),2)
        self.assertEqual(result['early_both'].sum(),1)
        self.assertEqual(result['wrong_launch'].sum(),1)

    def test_empty_denominator(self):
        from .score import FIELDS,VALUES,BASES
        z=pd.DataFrame(columns=FIELDS+VALUES+BASES)
        self.assertTrue(pd.isna(summary(z)['launch_rate']))

    def test_same_sides_required(self):
        a=pd.DataFrame(dict(window='primary',method='W',side=['long','short','all']*2,
                            n=[100,500,600]*2,right=[69,400,469]*2))
        ci=pd.DataFrame(dict(lag=[180]*4+[360]*2,low=[.01]*6,delta=[.04]*6))
        self.assertFalse(outcome(a,ci)['passed'])
        a.loc[a.side=='long','right']=70
        a.loc[a.side=='all','right']=470
        self.assertTrue(outcome(a,ci)['passed'])
