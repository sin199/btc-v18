import unittest
import numpy as np
from .grid import section
from .verify import alternate
from .score import summarize


class Delayed(unittest.TestCase):
    def check(self,x):
        t=1700000000000
        a=section(np.array([t]),x[None,:,:])
        np.testing.assert_array_equal(a.iloc[:,1:],alternate(x,t))
        return a

    def test_holes_and_exact_borders(self):
        x=np.zeros((2170,14),dtype=np.int64)
        for j in [189,200,250,300,360,1980,2169]:
            x[j,:4]=[1700000000000+j*1000+999,10000,10000,10000]
            x[j,7]=1
        x[200,2]=10020
        x[200,3]=9980
        x[250,3]=9980
        a=self.check(x)
        self.assertEqual(a.iloc[0].entry,10000)
        self.assertEqual(a.iloc[10].entry,0)
        self.assertEqual((a.iloc[0].hit_sec,a.iloc[0].side),(20,0))
        self.assertEqual(a.iloc[-1].end,10000)

    def test_every_second(self):
        rng=np.random.default_rng(714)
        x=np.zeros((2170,14),dtype=np.int64)
        x[:,0]=1700000000000+1000*np.arange(2170)
        x[:,1:4]=(5500011+rng.integers(-60,61,2170).cumsum())[:,None]
        x[:,7]=1
        x[1430,2]+=11600
        x[1500,3]-=13000
        x[rng.random(len(x))<.42]=0
        self.check(x)
        self.check(np.zeros_like(x))

    def test_middle_is_not_necessarily_correct(self):
        a=np.ones((4,181),int)
        a[1,32]=-1
        a[2,155]=0
        a[3,:]=-1
        valid=np.ones(a.shape,bool)
        u,v=summarize(np.arange(4),np.array([1,1,1,-1]),a,a,valid,valid,~valid,a==0)
        self.assertEqual(u.both_first.sum(),4)
        self.assertEqual(u.hidden_opposite.sum(),1)
        self.assertEqual(u.hidden_unresolved.sum(),1)
        self.assertEqual(u.always_first.sum(),2)
        self.assertEqual(v.same.min(),3)
