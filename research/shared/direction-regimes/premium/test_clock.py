"""Check cutoffs, label isolation, ranking and counterfactual timers with hand cases."""
import unittest
import numpy as np
import pandas as pd
from .features import make,train_labels,pressure
from .clock import rank,passing,run_timer,timers
from .files import MIN, DAY, START, utc


def grid(n):
    a=np.full((n,7),100000,dtype=np.int64)
    a[:,4:]=[100,50,2]
    return a


class Features(unittest.TestCase):
    def test_exclusive_window(self):
        x=np.full(100,-30000.)
        x[69]=20000
        x[70:]=1.e12
        a,b,c=pressure(x,np.array([70]),np.array([.5]))[0]
        self.assertAlmostEqual(a,4.)
        self.assertAlmostEqual(b,1-5/60)
        self.assertGreater(c,0.)
        self.assertLess(c,.5)

    def test_never_impute(self):
        x=np.zeros(100)
        x[10]=np.nan
        a=pressure(x,np.array([70,71]),np.ones(2))
        self.assertTrue(np.isnan(a[0]).all())
        self.assertEqual(a[1].tolist(),[0.,0.,0.])

    def test_late_premium(self):
        k=grid(100)
        p=np.zeros(100)
        p[69]=np.nan
        f=make(k,p,np.array([START+70*MIN]))
        self.assertTrue(pd.isna(f.b.iat[0]))
        self.assertEqual(f.late_b.iat[0],0.)
        self.assertEqual(f.before.iat[0],1)

    def test_prefix(self):
        k=grid(130)
        t=np.array([START+70*MIN])
        p=np.arange(130,dtype=float)
        f=make(k[:71],p[:70],t)
        k[71:]=0
        p[70:]=np.nan
        pd.testing.assert_frame_equal(f,make(k,p,t))

    def test_ten_min_boundary(self):
        k=grid(128)
        k[60,1]=100200
        t=np.array([START+70*MIN])
        self.assertEqual(make(k,np.ones(128),t).quiet.iat[0],1)
        k[60,1]+=1
        self.assertEqual(make(k,np.ones(128),t).quiet.iat[0],0)

    def test_label_cutoff(self):
        k=grid(70*1440)
        start=utc('2021-09-01')
        a=start-DAY-37*MIN
        j=(a-START)//MIN
        k[j+33,0]+=10
        k[j+36,0]+=10
        f=pd.DataFrame({'t':[a,a+MIN],'quiet':1,'before':1})
        self.assertEqual(train_labels(f,k,start).values.tolist(),[[start,a,1,0]])
        k[j+36,0]-=11
        self.assertEqual(train_labels(f,k,start).values.tolist(),[[start,a,0,0]])
        k[j+1,4]=0
        self.assertTrue(train_labels(f,k,start).empty)


class Clock(unittest.TestCase):
    def test_aging_and_ties(self):
        t=np.array([0,1,2,3,30*DAY,30*DAY+1])
        n,v=rank(t,np.array([-2,1,0,3,2,2]),1)
        self.assertEqual(n.tolist(),[0,1,0,2,3,3])
        self.assertEqual(v.tolist(),[0,0,0,2,2,2])

    def test_never_rank_future(self):
        t=np.arange(480)*15*MIN
        x=np.arange(len(t))+1
        first=rank(t,x,0)
        x[444:]=10**7
        second=rank(t,x,0)
        for a,b in zip(first,second):
            np.testing.assert_array_equal(a[:444],b[:444])

    def test_minimum_population(self):
        self.assertTrue(passing(400,392))
        self.assertFalse(passing(400,391))
        self.assertFalse(passing(399,399))

    def test_cooldown(self):
        t=np.array([1,60,61,62,120,121])*MIN
        act,why=run_timer(t,np.array([1,1,1,0,1,1]))
        self.assertEqual(act.tolist(),[1,-1,1,0,-1,1])
        self.assertEqual(why.tolist(),[0,MIN,0,0,61*MIN,0])

    def test_chain(self):
        # Refusing one time can admit a second and block a third.
        f=pd.DataFrame({'t':np.array([5,35,65,95])*MIN,'P':1,'D':[-1,1,1,1]})
        for k in 'PCDL':
            f[k+'_n']=400
            f[k+'_le']=400
        f=timers(f)
        self.assertEqual(f.P_act.tolist(),[1,-1,1,-1])
        self.assertEqual(f.V_act.tolist(),[0,1,-1,1])
        self.assertEqual(f.V_blocked_by.tolist(),[0,0,35*MIN,0])

    def test_duplicate_time(self):
        with self.assertRaises(ValueError):
            run_timer(np.array([2,2]),np.array([1,1]))


if __name__=='__main__':
    unittest.main()
