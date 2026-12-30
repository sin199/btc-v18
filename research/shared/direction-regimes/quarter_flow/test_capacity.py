import itertools
import unittest

from .capacity import optimize


class TestCapacity(unittest.TestCase):
    def test_threshold_and_missing(self):
        rows = [(1, 1, 1, 1)]*7 + [(-1, -1, -1, -1)]*4 + [(0, 0, -1, -1)]*2
        self.assertEqual(optimize(rows, "first")[0]["ceiling"], 12)
        self.assertEqual(optimize(rows, "joint")[0]["ceiling"], 10)

    def test_joint_same_subset(self):
        rows = [(1, 1, 1, 1)]*4 + [(-1, 1, 1, 1), (1, -1, -1, 1), (0, -1, 1, -1),
                                     (-1, 0, -1, -1), (0, 0, -1, -1), (1, -1, -1, -1)]
        for name, ids in (("first", [0, 1]), ("end", [2, 3]), ("joint", range(4))):
            best = 0
            for z in itertools.product([0, 1], repeat=len(rows)):
                sets = [[r[i] for r, x in zip(rows, z, strict=True) if x and r[i]] for i in ids]
                if all(u and u.count(1)*10 >= 7*len(u) for u in sets):
                    best = max(best, sum(z))
            self.assertEqual(optimize(rows, name)[0]["ceiling"], best)
