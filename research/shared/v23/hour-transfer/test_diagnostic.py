import itertools
import unittest

from diagnostic import ceiling
from check_diagnostic import best_for_each_size


class TestCeiling(unittest.TestCase):
    def test_all_subsets(self):
        # Independent exhaustive subsets for every 4-way histogram of up to 8 alerts.
        for b, f, s, z in itertools.product(range(9), repeat=4):
            if b+f+s+z > 8:
                continue
            pool = [(1, 1)]*b+[(1, 0)]*f+[(0, 1)]*s+[(0, 0)]*z
            check = best_for_each_size(b, f, s, z)
            for k in range(1, len(pool)+1):
                optimum = max(min(map(sum, zip(*part))) for part in itertools.combinations(pool, k))
                self.assertEqual(optimum, ceiling(b, f, s, k))
                self.assertEqual(optimum, check[k])

    def test_disjoint_winners(self):
        self.assertEqual(ceiling(0, 30, 30, 45), 22)
        self.assertEqual(ceiling(4, 50, 1, 10), 5)
