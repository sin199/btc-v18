import unittest

import numpy as np
import pandas as pd

from replay8 import cash, DAY
from score8 import STRATA, mark, cells, standardized, measures


class Accounting(unittest.TestCase):
    def test_costs_on_last_bar(self):
        raw = np.full((96,5), 100.)
        raw[95,3] = 99.
        slot = (.001,100.,"reported")
        for side in (1, -1):
            early = cash(raw,side,1,95,"reversal",slot)
            end = cash(raw,side,1,95,"expiry",slot)
            self.assertEqual(early["exit"],100)
            self.assertAlmostEqual(early["funded"],-14.)
            self.assertAlmostEqual(early["stress_funded"],-30.)
            self.assertEqual(end["exit"],99)
            self.assertAlmostEqual(end["funding"],-side*10)

    def test_skip_and_unpriced_are_distinct(self):
        raw = np.full((96,5),100.)
        raw[1,4] = 0
        skip = cash(raw,1,-1,-1,"skip",None)
        missing = cash(raw,1,1,95,"expiry",None)
        self.assertEqual(skip["funded"],0.)
        self.assertTrue(np.isnan(missing["funded"]))
        self.assertEqual(missing["status"],"missing")

    def test_unmatched_and_first(self):
        # Repeated picks in the same episode, including a preceding unselected row.
        v = np.array([5.,10.,20.,40.,30.,1000.])
        frame = pd.DataFrame(dict(t=np.arange(6)*DAY, band=[0,0,0,1,1,2],
            episode=[0,0,0,3,3,5], chosen=[False,True,True,True,False,True],
            funded=v,gross=v,funding=0.,stress_funded=v,status="fill"))
        b = mark(frame.iloc[::-1])
        self.assertEqual(b.loc[b["first"],"funded"].tolist(), [10.,40.,1000.])
        r = standardized(cells(b,STRATA))
        self.assertEqual(r["matched"],3)
        self.assertAlmostEqual(r["adjusted"],10)
        raw = np.array([[3,1050,2,30,1,5,1,40,1,30,1,1000,0,0]],dtype=float)
        np.testing.assert_allclose(measures(raw)[0], [267.5,10,350])
        raw[0,4:6] = 0.
        raw[0,8:10] = 0.
        self.assertTrue(np.isnan(measures(raw)[0,1]))


if __name__ == "__main__":
    unittest.main()
