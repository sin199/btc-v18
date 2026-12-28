"""Fabricated bars and pure calendar checks. No historical outcomes are read."""
import unittest

import numpy as np
import pandas as pd

from .design import FULL, M, verify
from .forecast import sessions, visible, lock
from paired_impact.early.learn import first_goal


class Schedule(unittest.TestCase):
    def test_days(self):
        f = sessions()
        self.assertTrue(f.t.is_monotonic_increasing)
        self.assertTrue((f.groupby("day").size()==2).all())
        n = f.groupby(["window","clock"]).size()
        self.assertEqual(n["primary","15:50"],651)
        self.assertEqual(n["recent","15:50"],131)
        self.assertEqual(n["train","15:50"],522)
        self.assertEqual(f.iloc[-1].day,"2026-11-30")

    def test_weekends_and_dst(self):
        df = sessions()
        for day,h in [("2024-03-08",20),("2024-03-11",19),("2025-10-31",19),
                      ("2025-11-03",20),("2024-12-25",20),("2026-07-03",19)]:
            t, = df[(df.day==day)&(df.clock=="15:50")].t
            self.assertEqual(pd.to_datetime(t+M,unit="ms",utc=True).strftime("%Y-%m-%d %H:%M"),
                             f"{day} {h}:50")
        self.assertNotIn("2024-03-10",set(df.day))


class Observability(unittest.TestCase):
    def setUp(self):
        self.a = np.tile([10000,10000,10000,10000,20,10,1],(92,1))
        self.b = self.a.copy()

    def test_truncated(self):
        self.b[48:,4] = 0
        self.a[50:,4] = 0
        x = visible(self.a,self.b,49)
        self.assertEqual(x,[0,0,0,.5,0,0,0,0,0,0,0])
        self.assertEqual(x,visible(self.a[:50],self.b[:48],49))
        with self.assertRaises(ValueError):
            visible(self.a[:49],self.b,49)
        with self.assertRaises(ValueError):
            visible(self.a,self.b[:47],49)

    def test_missing(self):
        self.a[0,4] = 0
        self.assertIsNone(visible(self.a,self.b,49))
        self.a[0,4] = 20
        self.b[47,4] = 0
        self.assertIsNone(visible(self.a,self.b,49))

    def test_selected_minutes(self):
        self.b[47,3] += 3
        self.a[49,3] -= 10
        self.a[49,2] -= 20
        self.b[39,5] = 0
        self.a[40:,5] = 20
        values = visible(self.a,self.b,49)
        self.assertEqual(values,[-10,-10,20,0.5,-3,.2,1,-1/48,0,-1,-1])

    def test_no_refresh_in_baseline(self):
        self.a[50:55,3] = 10008
        self.assertEqual(visible(self.a,self.b,49)[0],0)
        self.assertEqual(visible(self.a,self.b,54)[0],8)

    def test_training_endpoint(self):
        ix = np.array([1])
        self.a[1+6+5,1] = 10020
        self.assertEqual(first_goal(self.a,ix,6)[0],1)
        self.a[1+6+5,2] = 9980
        self.assertEqual(first_goal(self.a,ix,6)[0],0)
        self.a[1+6+5,2] = 10000
        self.a[2,2] = 9980
        self.assertEqual(first_goal(self.a,ix,6)[0],0)

    def test_ties_and_unavailable(self):
        table = sessions().iloc[:2].copy()
        table[FULL+["s15","s50"]] = 0.
        table.loc[1,FULL+["s15","s50"]] = np.nan
        theta = {tag:dict(mean=[0]*k,sd=[1]*k,up=[0]*(k+1),down=[0]*(k+1))
                 for tag,k in (("P",4),("W",9))}
        z = lock(table,theta)
        self.assertEqual(z.available.tolist(),[1,0])
        self.assertEqual(z.W.tolist(),[0,0])
        self.assertEqual(z.long.tolist(),[1,0])


if __name__=="__main__":
    verify()
    unittest.main()
