"""Small examples enumerate all omissions and signs, independently of both bound methods."""
from itertools import combinations_with_replacement, product
import unittest
import numpy as np

from .limits import partition,optimal
from .audit_limits import feasible,maximum

CHOICES = [(1,1),(1,-1),(1,0),(0,1),(0,0)]


def brute(rows):
    best = 0
    for signs in product((-1,0,1),repeat=len(rows)):
        n = sum(abs(d) for d in signs)
        if n>best and all(10*sum(d*x[j]>0 for d,x in zip(signs,rows,strict=True))>=7*n
                          for j in range(2)):
            best = n
    return best


class Bounds(unittest.TestCase):
    def test_small_worlds(self):
        for n in range(1,6):
            for sample in combinations_with_replacement(CHOICES,n):
                a,b = np.asarray(sample).T
                counts = partition(a,b)
                answer = brute(sample)
                self.assertEqual(maximum(counts),answer)
                self.assertEqual(optimal(counts),answer)

    def test_full_precision_cut(self):
        self.assertTrue(feasible(10,7,0,0,0,3))
        self.assertFalse(feasible(10,6,1,0,0,3))
        self.assertEqual(maximum([4,6,0,0,0]),10)
        self.assertEqual(maximum([0,0,125,73,102]),0)
        self.assertEqual(optimal((0,0,0,0,0)),0)

    def test_sufficient_for_goal(self):
        self.assertTrue(feasible(600,240,411,0,0,0))
        self.assertFalse(feasible(600,239,412,0,0,0))
        self.assertEqual(maximum([7,0,0,0,3]),10)


if __name__=="__main__":
    unittest.main()
