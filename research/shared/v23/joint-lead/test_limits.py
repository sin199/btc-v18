from itertools import combinations, combinations_with_replacement
import unittest

from limits import best, minimum_unready, additions


class Limits(unittest.TestCase):
    def test_against_sets(self):
        # 0..3 = ready (both, fast, slow, neither). 4..7 = not ready.
        for n in range(6):
            for cases in combinations_with_replacement(range(8), n):
                ready = tuple(cases.count(i) for i in range(4))
                total = tuple(cases.count(i+4)+ready[i] for i in range(4))
                by_size = []
                for k in range(n+2):
                    exact = []
                    for chosen in combinations(cases, k):
                        fast = sum(i%4 in (0, 1) for i in chosen)
                        slow = sum(i%4 in (0, 2) for i in chosen)
                        exact.append((min(fast, slow), sum(i >= 4 for i in chosen)))
                    by_size.append(max((h for h, _ in exact), default=-1))
                    self.assertEqual(best(total, k), by_size[k])
                    for goal in range(k+1):
                        opt = min((s for h, s in exact if h >= goal), default=-1)
                        self.assertEqual(minimum_unready(total, ready, k, goal), opt)
                        extra = min(k-i for i, h in enumerate(by_size)
                                    if h >= 0 and h+k-i >= goal)
                        self.assertEqual(additions(total, k, goal), extra)
