from itertools import product, combinations_with_replacement
from unittest import TestCase

import pandas as pd

from .lead import cause, possible, REASONS
from .audit_lead import allocate


class Lead(TestCase):
    def test_conflicts_cannot_count_twice(self):
        values = [(1, 1), (-1, 0), (0, 1), (-1, 1), (0, 0)]
        for source in combinations_with_replacement(range(5), 5):
            best = [0]*6
            for signed in product([-1, 0, 1], repeat=5):
                fast = slow = used = 0
                for i, sign in zip(source, signed):
                    if sign:
                        used += 1
                        fast += values[i][0] == sign
                        slow += values[i][1] == sign
                best[used] = max(best[used], min(fast, slow))
            profile = [source.count(j) for j in range(4)]
            for n, k in enumerate(best):
                self.assertEqual(allocate(n, *profile), k)
                self.assertTrue(possible(n, k, *profile))
                self.assertFalse(possible(n, k+1, *profile))

    def test_precedence(self):
        t = pd.DataFrame(dict(path=[0]+[1]*8, priced=1, pre=[1, 0]+[-1]*7,
                              at=[1, 1, -1, 4, 5, 10, 29, 5, 29],
                              first_side=[0, 1, 0, 0, 0, -1, 1, 1, 1],
                              early=[0]*5+[-1, 1, 1, 1], actual=1, X=[1]*6+[0, -1, 1]))
        why, ideal = cause(t, "X")
        self.assertEqual(why.tolist(), REASONS)
        self.assertEqual(ideal.tolist(), [0]*6+[1]*3)
