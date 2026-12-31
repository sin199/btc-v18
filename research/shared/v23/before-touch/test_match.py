from itertools import combinations, product
import unittest
import numpy as np
from match import exact


class MatchedClock(unittest.TestCase):
    def test_enumeration(self):
        groups = [(7,3,2),(4,3,3),(5,0,2),(9,1,0),(2,1,2)]
        samples = [[sum(i < K for i in subset) for subset in combinations(range(N), n)]
                   for N, K, n in groups]
        totals = [sum(x) for x in product(*samples)]
        mean, low, high = exact(groups)
        self.assertAlmostEqual(mean, np.mean(totals))
        np.testing.assert_equal([low,high], np.quantile(totals,[.025,.975],method="inverted_cdf"))

    def test_edge_cases(self):
        self.assertEqual(exact([(10,0,9),(10,10,7)]), (7.0,7,7))
        with self.assertRaises(ValueError):
            exact([(3,2,4)])


if __name__ == "__main__":
    unittest.main()
