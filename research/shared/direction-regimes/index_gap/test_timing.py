"""Causal timing edge cases."""
import unittest

import numpy as np
from .audit_timing import predicted
from .timing import rank


class Timing(unittest.TestCase):
    def test_separate_sides_and_ties(self):
        s=np.array([1,-1]*20+[1,-1,1])
        v=np.array([3,5]*20+[4,5,3])
        r=rank(v,np.ones(len(v),dtype=bool),s)
        self.assertEqual(r.sent.tail(3).tolist(),[1,0,0])
        self.assertEqual(r.prior.tail(3).tolist(),[20,20,21])
        self.assertEqual(r["ge"].tail(3).tolist(),[0,20,21])

    def test_no_missing_in_history(self):
        r=rank(np.array([2,1,0,3]),np.array([True,False,True,True]),np.ones(4,dtype=int))
        self.assertEqual(r.reason.tolist(),["warm","missing","tie","warm"])
        self.assertEqual(r.prior.tolist(),[0,0,0,1])

    def test_future_and_rejections(self):
        x=np.arange(200,0,-1)
        def f(values):
            return rank(values,np.ones(len(values),dtype=bool),np.ones(len(values),dtype=int))
        self.assertTrue(f(x[:130]).equals(f(x).iloc[:130]))
        self.assertEqual(f(x).iloc[-1].prior,120)
        self.assertEqual(f(x).iloc[-1]["ge"],120)

    def test_high_sum_can_have_no_signed_margin(self):
        coef=dict(mean=[0],sd=[1],up=[0,1],down=[0,1])
        self.assertEqual(predicted([12],coef),predicted([4],coef))
        s,d=predicted([4],coef)
        self.assertEqual(d,0)
        self.assertGreater(s,100_000_000)
