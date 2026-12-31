from itertools import product
import unittest

import numpy as np
import pandas as pd

from data import M
from score import ARMS, bound, changes, crossed, pnl, waves


class Paired(unittest.TestCase):
    def test_strata_and_attribution(self):
        q = pd.DataFrame(dict(t=[0, 1, 2], A=[-1, -1, 1], D=1, F=-1, G=1,
                              U=[1, 1, -1], V=[1, 1, 1], S=1))
        z = crossed(q)
        self.assertEqual(len(z), 3*len(ARMS))
        z["lag"] = 2
        z["hit"] = z["use"] = (z.side == [1, -1, 1]*len(ARMS)).astype(int)
        rows = list(changes(z))
        x = next(r for r in rows if r["original"] == -1 and r["contrast"] == "V-A")
        self.assertEqual((x["gained"], x["lost"], x["net"], x["flips"]), (1, 1, 0, 2))
        x = next(r for r in rows if r["original"] == 1 and r["contrast"] == "V-U")
        self.assertEqual((x["n"], x["net"]), (1, 1))

    def test_ceiling_exhaustive(self):
        # Selected directions cannot depend on which lag the user experiences.
        choices = np.array([[1, 1], [1, -1], [-1, 1]])
        for case in product((-1, 0, 1), repeat=6):
            truth = np.array(case).reshape(3, 2)
            best = max((truth == np.array(s)[:, None]).sum(axis=0).min()
                       for s in product(*choices))
            self.assertEqual(bound(choices, truth), best)

    def test_one_call_no_dual_credit(self):
        self.assertEqual(bound(np.array([[1, -1]]), np.array([[1, -1]])), 0)

    def test_costs_and_gaps(self):
        q = pd.DataFrame(dict(t=[0,0,0], lag=2, entry=[10000,10000,0], exit=10030,
                              side=[1,-1,1], entry_ms=50, exit_ms=500))
        pnl(q, np.array([2*M+50,32*M+500,32*M+501]), np.array([6.,2.,4.]))
        self.assertEqual(q.events.tolist(), [1,1,0])
        self.assertEqual(q.net14[:2].tolist(), [14.,-42.])
        self.assertTrue(np.isnan(q.net30.iloc[2]))

    def test_endpoints(self):
        u = pd.DataFrame(dict(t=[0], side=[1]))
        w = pd.DataFrame(dict(touch=M*np.array([6,7,31,32]), side=[1,1,-1,-1], anchor=0))
        self.assertEqual(waves(u,w,2), dict(waves=4, caught=1, late=1, wrong=1, silent=2))


if __name__ == "__main__":
    unittest.main()
