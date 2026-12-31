import unittest
import pandas as pd
import numpy as np
from data import M
from score import crossed, pnl, waves, explain


class Paired(unittest.TestCase):
    def test_positions(self):
        q = pd.DataFrame(dict(t=[0,1], A=[1,0], B=[0,1], a=[1,-1], b=[-1,1], e=[1,1]))
        z = crossed(q)
        self.assertEqual(dict(zip(z.model, z.side)), dict(A=1,B=1,D=-1,E=-1,F=-1,G=1))
        self.assertEqual(set(z[z.t == 0].model), set("ADFG"))
        z["lag"] = 2
        z["hit"] = z["use"] = (z.side == 1).astype(int)
        delta = list(explain(z))
        self.assertEqual((delta[0]["direction"], delta[0]["timing"]), (1,-1))
        self.assertEqual((delta[1]["direction"], delta[1]["timing"]), (-1,1))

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
