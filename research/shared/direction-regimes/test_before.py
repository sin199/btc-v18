"""Synthetic contracts for data boundaries, ordering and rank ties."""
import unittest
import numpy as np
import pandas as pd
from fit import target, scaling, BOUNDARIES
from inputs import DAY, MIN, START, benchmark, complete
from rank import ranks, act


class Before(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(len(BOUNDARIES), 17)
        b = START+121*DAY+160*MIN
        p = np.ones((160, 9))
        p[:,0] = START+np.arange(160)*MIN
        k = np.array([10, 49, 86, 124, 125])
        frame = pd.DataFrame(dict(i=k, t=p[k,0].astype(int)))
        p[[42,45],1] = 2
        p[[51,54],1] = 2
        p[118,1] = 2
        p[121,5] = 0
        used, labels, dropped = target(frame, b, p)
        self.assertEqual(used.i.tolist(), [10,49,124])
        self.assertEqual(labels.tolist(), [[1,0],[0,1],[0,0]])
        self.assertEqual(dropped, 1)

    def test_scaling(self):
        x = np.array([[1.,7.],[2.,7.],[3.,7.]])
        low, high, mean, sd = scaling(x)
        np.testing.assert_allclose([low,high,mean], [[1.01,7.],[2.99,7.],[2.,7.]])
        self.assertEqual(sd[1], 1.)

    def test_lookback(self):
        k = np.arange(60,60+30*1350,30)
        levels = 1.+np.arange(len(k))*.00001
        a = benchmark(levels, np.ones(len(k)), k, np.ones(len(k), bool))
        self.assertTrue(np.isnan(a[1279]))
        self.assertEqual(a[1280], np.quantile(levels[:1280:2], .25))
        self.assertEqual(a[-1], np.quantile(levels[5:-1:2], .25))
        raw = np.ones((260,9))
        raw[242,5] = np.nan
        raw[3,5] = 0.
        self.assertEqual(complete(raw, np.array([243,244,245]), 241).tolist(), [False,False,False])
        raw[242,5] = 1.
        self.assertEqual(complete(raw, np.array([243,244,245]), 241).tolist(), [False,False,True])

    def test_histories(self):
        ts = np.array([0,1,2,3,4,5,120*DAY,120*DAY+1])
        n,ge = ranks(ts, [1,1,1,1,2,1,1,1], [2,3,-2,0,3,2,2,3])
        self.assertEqual(n.tolist(), [0,1,0,0,0,2,3,3])
        self.assertEqual(ge.tolist(), [0,0,0,0,0,2,3,1])

    def test_suppress(self):
        values = act(30*MIN*np.arange(8), np.array([1,-1,1,-2,0,3,-1,2]),
                     np.array([79,80,81,100,100,100,100,110]),
                     np.array([0,19,19,20,0,0,1,1]), 20)
        self.assertEqual(values.tolist(), [0,1,-1,0,0,1,-1,1])


if __name__=='__main__':
    unittest.main()
