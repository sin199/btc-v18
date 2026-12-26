"""Synthetic boundary tests only. These prices never enter any reported series."""
import unittest
import numpy as np

from events import contacts, valid_windows
from freeze import cooled, train_labels
from market import MIN, START, SPLITS
from price import first
from trapped import measure


class Edges(unittest.TestCase):
    def test_two_touch_order(self):
        # Level 10000. A near touch precisely 5bp away and precisely 20m earlier.
        extreme=np.full((3,240),9900,dtype=np.int64)
        close=extreme.copy()
        extreme[:,230]=10000
        extreme[0,210]=9995
        extreme[1,211]=9995
        extreme[2,210]=9995
        close[2,211:230]=9991
        a,b=contacts(extreme,close,np.array([1,1,1]),np.full(3,10000))
        self.assertEqual(list(a),[10,10,10])
        self.assertEqual(list(b),[30,0,0])
        _,b=contacts(20000-extreme,20000-close,np.array([-1,-1,-1]),np.full(3,10000))
        self.assertEqual(list(b),[30,0,0])

    def test_volume_endpoint(self):
        data=np.ones((248,9))
        k=np.array([240])
        data[245,5]=0
        self.assertTrue(valid_windows(data,k)[0])
        data[244,5]=0
        self.assertFalse(valid_windows(data,k)[0])

    def test_cooldown(self):
        times=np.array([0,59,60,61,119,120])*MIN
        flag=np.ones(len(times),int)
        picked=cooled(times,flag)
        self.assertEqual(picked.tolist(),[1,0,1,0,0,1])
        for i in range(len(times)):
            np.testing.assert_array_equal(picked[:i],cooled(times[:i],flag[:i]))

    def test_train_limit_and_missing(self):
        p=np.ones((60,6))
        p[:,0]=START+np.arange(60)*MIN
        p[31,1]=2
        p[35,1]=.5
        p[6,5]=0
        valid,y=train_labels(p,np.array([START,START+MIN]))
        self.assertEqual(y[0].tolist(),[1,-1])
        self.assertEqual(valid.tolist(),[True,False])
        p[-1,0]=SPLITS['fit'][1]
        with self.assertRaises(AssertionError):
            train_labels(p,np.array([START]))

    def test_dual_and_early(self):
        op=np.full(40,10000)
        hi,lo=op.copy(),op.copy()
        active=np.ones(40,bool)
        hi[5]=10020
        self.assertEqual([x.item() for x in first(np.array([0]),op,hi,lo,active)], [1,5])
        lo[5]=9980
        self.assertEqual([x.item() for x in first(np.array([0]),op,hi,lo,active)], [2,5])
        active[28]=False
        self.assertEqual([x.item() for x in first(np.array([0]),op,hi,lo,active)], [3,-1])

    def test_signed_vwap(self):
        # Equality at reference is inside. Exact 5bp retreat passes. Both directions checked.
        for s in [1,-1]:
            r=100000-10*s
            a=np.array([[1,0,100000,2,s],[2,1,r,18,-s]])
            b=np.array([[3,2,r-40*s,1,-s]])
            x=measure([a,a,a,b,b],s,r,r-40*s)
            self.assertEqual((x['early_out'],x['early_total'],x['X_ok']),(6,60,1))
            y=measure([a,a,a,b,b],s,r,r-39*s)
            self.assertEqual((y['X_ok'],y['I_ok']),(0,1))
            c=np.array([[4,3,100000,1,s],[5,4,100000,1,-s],[6,5,r,18,-s]])
            z=measure([c,c,c,b,b],s,r,r-40*s)
            self.assertEqual((z['X_ok'],z['I_ok']),(0,1))


if __name__=='__main__':
    unittest.main()
