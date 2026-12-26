import unittest
from itertools import combinations
from delivery.ceilings import balanced


class Limits(unittest.TestCase):
    def test_exhaustive(self):
        for n in range(1,8):
            for n11 in range(n+1):
                for n10 in range(n-n11+1):
                    for n01 in range(n-n11-n10+1):
                        labels = [(1,1)]*n11+[(1,0)]*n10+[(0,1)]*n01+[(0,0)]*(n-n11-n10-n01)
                        for k in range(1,n+1):
                            exact = max(min(map(sum,zip(*part))) for part in combinations(labels,k))
                            self.assertEqual(exact,balanced(n11,n10,n01,n,k))


if __name__=='__main__':
    unittest.main()
