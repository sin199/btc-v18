"""Test inclusive receipt, exclusive right ends, empty seconds and direction uncertainty."""
import unittest
import numpy as np

from .seconds import GRID,references,signs
from .seconds_grade import observed_count,robust


class Seconds(unittest.TestCase):
    def setUp(self):
        self.x=np.zeros((2,2220,14),dtype=np.int64)
        self.x[:,:,:5]=[0,10000,10000,10000,10000]
        self.x[:,:,7]=1
        self.x[:,:,0]=100000+1000*np.arange(2220)

    def test_first_fill_limit(self):
        self.x[0,180:189]=0
        self.x[1,180:190]=0
        self.x[0,1980:1989]=0
        self.x[1,1980:1990]=0
        for shift in (0,1800):
            when,p=references(self.x,shift)
            self.assertEqual(p[:,0].tolist(),[10000,0])
            self.assertEqual(when[0,0],100000+(189+shift)*1000)
            self.assertEqual(when[1,1],100000+(190+shift)*1000)
            self.assertEqual(p[0,-1],10000)

    def measure(self):
        return signs(self.x,np.array([10000,10000]),references(self.x,0)[1])

    def test_touch_and_prior(self):
        self.x[0,180,2]=10020
        self.x[1,180,3]=9980
        self.x[0,1980,3]=9980
        self.x[1,1980,2]=10020
        before,h,d=self.measure()
        self.assertEqual(before[:,:2].tolist(),[[-1,180],[-1,180]])
        self.assertEqual(h[:,:2].tolist(),[[0,1799],[0,1799]])
        self.assertEqual(d[:,:2].tolist(),[[1,-1],[-1,1]])

    def test_flat_tie_and_empty(self):
        self.x[0,360,2:4]=[10020,9980]
        self.x[1,400]=0
        pre,h,d=self.measure()
        self.assertEqual((pre[0,-1],h[0,-1],d[0,-1]),(-1,0,0))
        self.assertTrue((h[1]==-1).all())
        self.assertTrue((d==0).all())

    def test_interior_can_fail(self):
        x=np.ones((3,len(GRID)),dtype=int)
        x[0,1]=-1
        x[1,:]=-1
        x[2,:]=0
        n,ends=observed_count(x==1)
        self.assertEqual(n.tolist(),[180,0,0])
        self.assertEqual(ends.tolist(),[True,False,False])
        fixed,free=robust({"first":x},np.ones(3),2,"sample","toy")
        self.assertEqual(fixed["always_available"],0)
        self.assertEqual(free["always_available"],1)
        self.assertEqual(free["equal_top_hits"],361)
        self.assertAlmostEqual(free["equal_top_rate"],361/362)
