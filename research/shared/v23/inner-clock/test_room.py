from itertools import combinations, combinations_with_replacement
import unittest

import numpy as np
import pandas as pd

from data import CUT
from room import CATEGORIES, classify, best


class Attribution(unittest.TestCase):
    def test_joint_cases(self):
        f = pd.DataFrame(dict(t=[CUT[0]]*8, lag=2, first=6, entry_ms=1,
                              ready=1, touch=1, actual=1, exit=123))
        s = f.assign(lag=5)
        ms = np.zeros(40, dtype=int)
        f.loc[0, "ready"] = 0
        s.loc[0:1, "first"] = -2
        f.loc[1:2, "first"] = -1
        s.loc[2:3, "touch"] = 0
        f.loc[4, "first"] = 5
        s.loc[5, "touch"] = -1
        s.loc[6, "actual"] = 0
        self.assertEqual(list(classify(f, s, ms)), CATEGORIES)
        ms[7] = 1
        self.assertEqual(classify(f, s, ms)[4], "potential")

    def test_oracle(self):
        for n in range(7):
            for cases in combinations_with_replacement(range(4), n):
                freq = tuple(cases.count(i) for i in range(4))
                for k in range(n+2):
                    possible = (min(sum(i in (0, 1) for i in xs),
                                    sum(i in (0, 2) for i in xs))
                                for xs in combinations(cases, k))
                    self.assertEqual(best(freq, k), max(possible, default=-1))
