from unittest import TestCase
import numpy as np
import pandas as pd

from near.score import TEST,DAY,bootstrap
from spot.judgment import wave_responses,marks
from spot.prints.effects import side_terms


class TestResults(TestCase):
    def test_reselect_baseline_and_keep_empty_blocks(self):
        ts=np.array([TEST,TEST+7*DAY,TEST+14*DAY])
        n=np.array([1,1,0],bool)
        base=dict(N=n,C=n,Y=~n)
        c,best=bootstrap(ts,base,71)
        self.assertEqual(c['empty_weeks'],24)
        self.assertEqual(c['empty_draws'],best['empty_draws'])
        self.assertEqual(c['high'],0.)
        self.assertLess(best['low'],0.)
        self.assertEqual(best['high'],0.)

    def test_wave_edges_and_cooldown(self):
        t=np.array([TEST])
        send=t[0]+180000
        x=pd.DataFrame(dict(touch=send+np.array([299999,300000,1800000,1800001])))
        a=wave_responses(t,np.array([-1]),np.array([True]),180,x)
        self.assertEqual(a.tolist(),[0,-1,-1,0])
        with self.assertRaises(ValueError):
            wave_responses(np.array([TEST,TEST+3599999]),np.array([1,1]),np.ones(2,bool),180,x)

    def test_flat_tie_late_and_funding(self):
        q=pd.DataFrame(dict(entry=[10000]*5,end=[10000,10001,10001,9999,9999],pre_sec=[-1]*5,
                            side=[1,0,1,-1,-1],hit_sec=[300,300,299,1799,1800],full=1,valid=1,carry_bp=2.))
        # Second 1800 is outside the monitored window. Injecting it must fail closed.
        with self.assertRaisesRegex(ValueError,'first passage'):
            marks(np.array([1,1,1,-1,-1]),q)
        q.at[4,'hit_sec']=-1
        q.at[4,'side']=0
        m=marks(np.array([1,1,1,-1,-1]),q)
        self.assertEqual(m['right'].tolist(),[False,True,True,True,True])
        self.assertEqual(m['early'].tolist(),[False,False,False,True,False])
        self.assertTrue(m['tied'][1])
        self.assertAlmostEqual(m['net_bp'][3],1+2-7*1.9999)
        self.assertAlmostEqual(m['net_bp'][2],1-2-7*2.0001)

    def test_side_missing(self):
        d=dict(t=TEST,lag=180,entry=100,end=102,funding_usdt=0)
        for k,tick in [('start_buy',0),('start_sell',100),('finish_buy',102),('finish_sell',102)]:
            d[k]=tick
            d[k+'_jump']=0
            d[k+'_ms']=TEST+180000+1800000*k.startswith('finish') if tick else 0
        x=side_terms(pd.DataFrame([d]),np.array([1]))
        self.assertTrue(x['missing'][0])
        self.assertFalse(x['right'][0])
        self.assertTrue(np.isnan(x['net_bp'][0]))
