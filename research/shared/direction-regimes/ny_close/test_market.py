"""Synthetic tests for the resolution of the quote and wave clocks."""
import unittest
import numpy as np
from paired_impact.selector.waves import match
from .market import marks


class Pricing(unittest.TestCase):
    def setUp(self):
        self.t = np.array([1701463740000])
        self.x = np.zeros((1,2220,14),dtype=np.int64)
        self.ref = np.array([10000])

    def trade(self,k,px):
        self.x[0,k,:8] = [self.t[0]+1000*k+71,px,px,px,px,1,0,1]

    def test_first_print_within_ten_seconds(self):
        self.trade(189,10000)
        self.trade(1990,10000)
        q = marks(self.t,self.x,self.ref,self.ref,180).iloc[0]
        self.assertEqual((q.entry,q.end),(10000,0))
        self.assertEqual(q.entry_ms,self.t[0]+189071)

    def test_first_side_and_earliest_boundaries(self):
        self.trade(180,10000)
        self.trade(480,10020)
        self.trade(481,9980)
        self.trade(1980,10001)
        q = marks(self.t,self.x,self.ref,self.ref,180).iloc[0]
        self.assertEqual((q.hit_sec,q.first_side,q.end),(300,1,10001))
        self.x[0,480,3] = 9980
        q = marks(self.t,self.x,self.ref,self.ref,180).iloc[0]
        self.assertEqual((q.hit_sec,q.first_side),(300,0))

    def test_fresh_anchor(self):
        self.trade(5,10020)
        self.trade(304,10020)
        self.trade(390,10020)
        self.trade(2190,10035)
        q = marks(self.t,self.x,self.ref,self.ref+20,390).iloc[0]
        self.assertEqual((q.pre_sec,q.refresh_pre_sec,q.entry,q.end),(5,-1,10020,10035))
        self.trade(301,9999)
        q = marks(self.t,self.x,self.ref,self.ref+20,390).iloc[0]
        self.assertEqual(q.refresh_pre_sec,1)

    def test_no_print(self):
        q = marks(self.t,self.x,self.ref,self.ref,390).iloc[0]
        self.assertEqual((q.entry,q.end,q.hit_sec,q.first_side),(0,0,-1,0))

    def test_wave_window_includes_edges(self):
        for sec,side in [(299,0),(300,1),(1800,1),(1801,0)]:
            f = self.t+(180+sec)*1000
            _,out = match(f,self.t,np.ones(1,dtype=int),180,0)
            self.assertEqual(out[0],side)


if __name__=="__main__":
    unittest.main()
