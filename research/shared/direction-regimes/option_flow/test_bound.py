import unittest
from fractions import Fraction
from itertools import product
import random

from .bound import limit


class OracleTest(unittest.TestCase):
    def test_enumerate_small_cases(self):
        # Independent brute force over every vector of choices, including no touch and no signal.
        rng = random.Random(1227)
        for n in range(1, 9):
            for _ in range(25):
                a, b, x, y = [[rng.choice([-1, 0, 1]) for _ in range(n)] for _ in range(4)]
                u, v = sum(map(abs, a)), sum(map(abs, b))
                if not u or not v:
                    with self.assertRaises(ValueError):
                        limit(a, b, x, y)
                    continue
                candidates, gaps = [], []
                for w in product(*zip(x, y)):
                    j, k = (sum(int(q != 0 and q == r) for q, r in zip(t, w)) for t in (a, b))
                    candidates.append(min(Fraction(j, u), Fraction(k, v)))
                    gaps.append(max(0, (7*u+9)//10-j)+max(0, (7*v+9)//10-k))
                result = limit(a, b, x, y)
                self.assertEqual(max(candidates), Fraction(result["upper_num"], result["upper_den"]))
                self.assertEqual(min(gaps), result["min_missing"])
