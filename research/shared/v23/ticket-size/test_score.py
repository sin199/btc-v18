import unittest
from fractions import Fraction
from itertools import combinations, product

import numpy as np
import pandas as pd

from data import CUT, M
from sensitivity import identify
from score import ARMS, changes, crossed, pnl, waves, permutation


class Diagnostics(unittest.TestCase):
    def test_pricing_clock(self):
        u = pd.DataFrame(dict(t=[0, 0, 0], lag=2, entry=[10000, 10000, 0], exit=10030,
                              side=[1, -1, 1], entry_ms=50, exit_ms=500))
        pnl(u, np.array([2*M+50, 32*M+500, 32*M+501]), np.array([6., 2., 4.]))
        self.assertEqual(u.events.tolist(), [1, 1, 0])
        self.assertEqual(u.net14[:2].tolist(), [14., -42.])
        self.assertTrue(np.isnan(u.net30.iloc[2]))

    def test_wave_endpoints(self):
        u = pd.DataFrame(dict(t=[0], side=[1]))
        w = pd.DataFrame(dict(touch=M*np.array([6, 7, 31, 32]), side=[1, 1, -1, -1], anchor=0))
        self.assertEqual(waves(u, w, 2), dict(waves=4, caught=1, late=1, wrong=1, silent=2))

    def test_no_future_counts(self):
        t = CUT[0]+M*np.array([66])
        for minute in range(68):
            self.assertEqual(identify(t, np.arange(68) == minute)[0], 1 <= minute < 66)

    def test_strata(self):
        q = pd.DataFrame({m: [-1, -1, 1] for m in ARMS})
        q["t"] = [0, 1, 2]
        q["N"] = [1, 1, 1]
        z = crossed(q)
        z["lag"] = 2
        z["hit"] = z["use"] = (z.side == [1, -1, 1]*len(ARMS)).astype(int)
        x = next(r for r in changes(z) if r["original"] == -1 and r["contrast"] == "N-A")
        self.assertEqual((x["gained"], x["lost"], x["net"], x["flips"]), (1, 1, 0, 2))

    def test_label_permutations(self):
        for k in range(6):
            for j in range(5):
                expected, ways = permutation([(5, 2, k), (4, 3, j)])
                totals = [0]*(k+j+1)
                for a, b in product(combinations(range(5), k), combinations(range(4), j)):
                    totals[sum(x < 2 for x in a)+sum(x < 3 for x in b)] += 1
                self.assertEqual(totals, ways)
                self.assertEqual(expected, Fraction(2*k, 5)+Fraction(3*j, 4))
