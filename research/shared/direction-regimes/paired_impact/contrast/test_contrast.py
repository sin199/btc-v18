"""Edge decisions for the conditional-ranking diagnostic."""
from unittest import TestCase
import numpy as np
import pandas as pd
from .ranking import signed
from .calibration import auc
from .audit_calibration import pair_auc
from .measure import verdict, compare


class Contrast(TestCase):
    def test_discount_common_activity(self):
        a,b = signed(np.array([.30,.04,.20]),np.array([.19,.01,.28]))
        self.assertGreater(a[0],a[1])
        self.assertLess(b[0],b[1])
        self.assertTrue((np.sign(b)==[1,1,-1]).all())

    def test_old_zero_stays_silent(self):
        s,n = signed(np.array([1.1e-8,.2]),np.array([1e-8,.2]))
        self.assertEqual(s.tolist(),[0,0])
        self.assertEqual(n.tolist(),[0,0])

    def test_ties_and_absent_class(self):
        for fun in (auc,pair_auc):
            self.assertEqual(fun([1,0,1,0],[2,1,1,0]),.875)
            self.assertEqual(fun([1,0],[.1,.1]),.5)
            self.assertIsNone(fun([0,0],[.2,.4]))

    def test_same_monthly_totals_give_identical_draws(self):
        rows = [dict(window="primary",month=str(m)[:7],method=arm,n=i+1,first_correct_180=i,
                     first_correct_360=i//2,both_lead=i//5)
                for arm in "NSF" for i,m in enumerate(pd.date_range("2023-12-01",periods=30,freq="MS"))]
        result = compare(pd.DataFrame(rows))
        self.assertEqual(len(result),6)
        self.assertTrue((result[["delta","lower","upper","empty"]]==0).all().all())

    def test_exact_seventy_and_missing_side(self):
        summary = pd.DataFrame([dict(window="primary",method="N",mode="first",group=g,
                                     lag=k,n=n,right=n*7//10)
                    for g,n in [("all",600),("long",100),("short",500)] for k in (180,360)])
        freq = pd.DataFrame([dict(window="primary",method=m,n=600,both_early=20) for m in "NS"])
        waves = pd.DataFrame([dict(window="primary",method=m,lag=k,edge=x,group="all",aligned=42)
                              for m in "NS" for k in (180,360) for x in (0,59)])
        intervals = pd.DataFrame([dict(lower=.01,empty=0)]*6)
        self.assertTrue(verdict(summary,freq,waves,intervals)["passed"])
        summary.loc[2,"n"]=99
        res = verdict(summary,freq,waves,intervals)
        self.assertFalse(res["passed"])
        self.assertFalse(res["checks"]["frequency"])
