import unittest
import numpy as np
from .receipt import quote, delta, intervals


class Receipt(unittest.TestCase):
    def setUp(self):
        # time, price in cents, taker side, identifier
        self.ticks = np.array([[10001, 90, 1, 10], [10001, 130, -1, 11],
                               [10002, 95, 1, 12], [12000, 80, -1, 14]])

    def test_same_millisecond_and_last_millisecond(self):
        got = quote(self.ticks,np.array([1,2,10001,10002,10003,12000,12001]),0)
        self.assertEqual(got[:,1].tolist(),[0,90,90,95,80,80,0])

    def test_side_filter(self):
        when = np.array([10001,10002])
        self.assertEqual(quote(self.ticks,when,1)[:,1].tolist(),[90,95])
        self.assertEqual(quote(self.ticks,when,-1)[:,1].tolist(),[130,80])
        self.assertTrue((quote(self.ticks[:0],when,0)==0).all())

    def test_missing_flat_and_strict(self):
        a = np.array([[20,90],[30,90],[0,0],[40,20]])
        b = np.array([[25,90],[35,70],[50,10],[45,80]])
        self.assertEqual(delta(a,b,1)[0].tolist(),[False,False,False,True])
        self.assertEqual(delta(a,b,-1)[0].tolist(),[False,True,False,False])
        self.assertEqual(delta(a,b,-1)[1].tolist(),[False,False,True,False])

    def test_interval_boundaries(self):
        data = np.array([-1,0,0,0,1,-1,-1])
        result = intervals("first",data)
        self.assertEqual(result.start_ms.tolist(),[180000,180001,180004,180005])
        self.assertEqual(result.end_ms.tolist(),[180000,180003,180004,180006])
        np.testing.assert_array_equal(np.repeat(result.delta.values,result.total_ms.values), data)
