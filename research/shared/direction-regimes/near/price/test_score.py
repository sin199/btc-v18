import unittest
import pandas as pd
import numpy as np
from near.price.score import MONTHS,MAIN,BASIC,methods,intervals,decisions
from spot.judgment import marks,wave_responses,totals


class Score(unittest.TestCase):
    def test_saved_vs_fewer(self):
        f=pd.DataFrame(dict(P_act=[1,1,-1],Q_act=[0,1,1],P=[-9,2,2],renew=[1,1,1],
                            untouched=[1,1,1],move15=[-1,0,1],move1=[1,-1,1]))
        a=methods(f)
        self.assertEqual(a['J'][0].tolist(),[True,True,False])
        self.assertEqual(a['J'][1].tolist(),[1,1,1])
        self.assertEqual(a['Q'][0].tolist(),[False,True,True])
        self.assertEqual(a['fade15'][1].tolist(),[1,0,-1])

    def test_cost_and_missing_not_wins(self):
        q=pd.DataFrame(dict(entry=[10000]*5,end=[10100,9900,10000,0,10100],valid=[1,1,1,0,1],
                         full=[1,1,1,0,1],hit_sec=[300,300,-1,-1,300],pre_sec=[-1,12,-1,-1,-1],
                         side=[1,-1,0,0,1],carry_bp=[1,1,0,np.nan,0]))
        r=marks(np.array([1,-1,1,-1,0]),q)
        a=totals(r,np.ones(5,bool))
        self.assertEqual((a['n'],a['right'],a['early'],a['missing'],a['abstain'],a['flat']),(5,2,1,1,1,1))
        self.assertAlmostEqual(r['net_bp'][0],100-1-7*2.01)
        self.assertAlmostEqual(r['net_bp'][1],100+1-7*1.99)

    def test_touch_boundaries_and_shift(self):
        t=np.array([0])
        w=pd.DataFrame(dict(touch=np.array([299999,300000,1800000,1800001])+180000))
        def get(z):
            return wave_responses(t,np.array([1]),np.array([True]),180,w,z).tolist()
        self.assertEqual(get(0),[0,1,1,0])
        self.assertEqual(get(59),[1,1,0,0])

    def test_reselection_and_different_denominators(self):
        r=[]
        for d in [180,360]:
            for i,m in enumerate(MONTHS):
                for k,n,ok in zip(MAIN+BASIC,[4,4,2]+[4]*6,[2,3,1,4*(i%2),4*(1-i%2),0,0,0,0],strict=True):
                    r.append(dict(lag=d,month=m,model=k,side='all',n=n,right=ok))
        tests=intervals(pd.DataFrame(r))
        a=tests[tests.lag==180].set_index('model')
        self.assertLess(a.loc['P','low'],0)
        self.assertEqual(a.loc['P','high'],0)
        self.assertEqual(a.loc['Q','delta'],0)
        self.assertEqual(a.loc['J','low'],.25)
        self.assertEqual(a.loc['P','baseline'],'trend15|fade15')

    def test_side_condition_cannot_be_masked_by_pooled_rate(self):
        summary=pd.DataFrame([dict(model=k,side=z,lag=d,n=650 if z=='all' else 325,
                                   reference='any',rate=.69 if z=='short' and d==360 else .75)
                  for k in MAIN for z in ['all','long','short'] for d in [180,360]])
        test=pd.DataFrame([dict(model=k,lag=d,low=.01,delta=.05) for k in MAIN for d in [180,360]])
        result=decisions(summary,test)
        self.assertFalse(any(x['passed'] for x in result.values()))
        self.assertFalse(result['Q']['criteria']['accuracy'])
