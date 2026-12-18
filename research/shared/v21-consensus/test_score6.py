"""Check loss threshold, common support, circular blocks and missing quotes."""
import unittest

import numpy as np
import pandas as pd

from score6 import bootstrap, matched, measures
from market6 import HISTORY, END, DAY, SLOT
import verify_stats6


class ScoreTest(unittest.TestCase):
    def test_losses_and_stress(self):
        x = np.array([-101.,-100.,-99.,0.,210.,np.nan])
        g = pd.DataFrame(dict(status=["fill"]*5+["missing"],funded=x,net=x-1,funding=1.,
                              gross=x+13,stress_funded=x-16,delay_funded=x))
        r = measures(g)
        self.assertEqual((r["large_losses"],r["missing"],r["fills"]),(2,1,5))
        self.assertEqual(r["large_rate"],.4)
        self.assertEqual(r["tail5"],-101)
        self.assertEqual(r["ex_top3"],-100.5)
        self.assertEqual(r["drawdown"],300.)

    def test_weighted_and_unmatched(self):
        g = pd.DataFrame(dict(t=HISTORY+np.arange(6)*DAY+SLOT,
                              side=[1,1,1,-1,-1,-1],funded=[120.,100.,10.,30.,50.,-110.],
                              group=["agree","agree","split","agree","split","agree"],status="fill"))
        g.loc[5,"t"] += SLOT
        _,r = matched(g)
        self.assertEqual((r["matched"],r["unsupported"]),(3,1))
        self.assertEqual(r["matched_gap_bp"],60.)
        self.assertEqual(r["matched_loss_gap"],0.)

    def test_intervals(self):
        days = np.arange(HISTORY,END,DAY)
        t = (days[:,None]+[SLOT,2*SLOT]).ravel()
        i = np.arange(len(t))
        g = pd.DataFrame(dict(t=t,group=np.where(i%2==0,"agree","split"),status="fill",
                              funded=np.where(i%2==0,50.,-100.),period="main",venue="bn",window="open"))
        tests = pd.DataFrame(bootstrap(g))
        verify_stats6.check(g,tests)
        for col in ["lo","hi","estimate"]:
            np.testing.assert_allclose(tests[col],[50.,150.,1.])
        g.loc[i%11==0,"status"] = "missing"
        g.loc[i%5==0,"funded"] = 0.
        verify_stats6.check(g,pd.DataFrame(bootstrap(g)))
        with self.assertRaises(AssertionError):
            verify_stats6.check(g,tests)
