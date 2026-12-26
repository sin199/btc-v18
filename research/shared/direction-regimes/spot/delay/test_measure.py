import unittest
import numpy as np
import pandas as pd
from spot.delay.measure import reference, path, match
from spot.source import STEP


class Latency(unittest.TestCase):
    def test_ten_seconds(self):
        a = np.zeros((1,2170,14),np.int64)
        a[0,[190,191,2169],0] = 1
        a[0,[190,191,2169],1] = [125,126,130]
        q = reference(a,0,180)
        self.assertEqual(q[0,0],0)
        self.assertEqual(q[0,1],125)
        self.assertEqual(q[0,10],125)
        self.assertEqual(q[0,11],126)
        last = reference(a,0,1980)
        self.assertEqual(last[0,-1],130)
        self.assertEqual(last[0,-2],0)

    def test_flat_and_cost(self):
        a = np.array([[10000,10000],[10000,10000]])
        q = dict(in_any=a,out_any=a+np.array([100,0]),in_sell=a,in_buy=a+100,
                 out_sell=a,out_buy=a-10)
        fee = np.array([.05,.05])[:,None]
        s = np.array([1,-1])
        hit,no,base,stress = path(q,s,fee,'any')
        np.testing.assert_array_equal(hit,[[True,False],[False,False]])
        self.assertFalse(no.any())
        np.testing.assert_allclose(base[:,0],[95-7*2.01,-95-7*2.01])
        np.testing.assert_allclose(stress[:,1],[-35,-25])
        np.testing.assert_array_equal(path(q,s,fee,'side')[0][:,0],[False,True])

    def test_recall_bounds(self):
        t = np.array([0,100*STEP])
        events = pd.DataFrame(dict(touch=[8*STEP,133*STEP],side=[1,-1]))
        count = match(t,events,0)
        self.assertEqual(count[0,0],1)
        self.assertEqual(count[0,1],0)
        self.assertEqual(count[1,0],-1)
        self.assertEqual(match(t,events,59)[1,0],0)
