"""Ternary exhaustive enumeration and dense-to-sparse controls, no study outcomes."""
from collections import Counter
from itertools import product
import random
import unittest

import numpy as np
from .caps import linear_minimum
from .check_caps import switches
from .check_grid import dense, seconds as audit_seconds, detail, CLOCK
from .path import account, lookup


def enumeration(rows, n, floor):
    best = None
    for decision in product(*[(0, s, -s) if may else (0, s) for s, z, may in rows]):
        if sum(v != 0 for v in decision) != n:
            continue
        ok = True
        for side in (1, -1):
            issued = decision.count(side)
            correct = sum(d == z == side for d, (x, z, may) in zip(decision, rows))
            ok &= issued >= floor and 10*correct >= 7*issued
        if ok:
            edits = sum(d == -x for d, (x, z, may) in zip(decision, rows))
            best = edits if best is None else min(best, edits)
    return best


class TestProof(unittest.TestCase):
    def test_tiny(self):
        rng = random.Random(291226)
        for i in range(100):
            size = rng.randint(3, 8)
            rows = [(rng.choice((-1, 1)), rng.choice((-1, 0, 1, -1, 1)), rng.choice((True, False)))
                    for _ in range(size)]
            n = rng.randint(2, size)
            truth = enumeration(rows, n, 1)
            self.assertEqual(switches(Counter(rows), n, 1), truth, i)
            self.assertEqual(linear_minimum(Counter(rows), n, 1), truth, i)

    def test_large(self):
        rng = random.Random(71122)
        for i in range(45):
            groups = Counter()
            for x, z, mobile in product((-1, 1), (-1, 0, 1), (True, False)):
                groups[x, z, mobile] = rng.randint(1, 160)
            self.assertEqual(linear_minimum(groups), switches(groups), i)
        # 40 changes give 420 overall but allow floor(1800/7)+floor(2400/7) = 599.
        toy = {(1, 1, False): 140, (-1, -1, False): 240, (-1, 1, True): 175, (1, 0, False): 170}
        self.assertEqual(linear_minimum(toy), 41)
        self.assertEqual(switches(toy), 41)

    def test_agreement(self):
        rng = np.random.default_rng(222)
        for n in (0, 13, 100, 1500):
            arrays = []
            for j in range(2):
                sizes = np.sort(rng.choice(190000, n, replace=False))+120000
                price = rng.integers(9850000, 10150000, size=n)
                arrays.append((sizes, price))
                truth = dense(np.column_stack([sizes, price]))
                for actual, expected in zip(lookup(sizes, price, CLOCK), truth):
                    np.testing.assert_array_equal(actual, expected)
            a, b = arrays
            h = rng.integers(9985000, 10020000, size=2100)
            l = h-rng.integers(0, 4000, size=2100)
            h[::5], l[::5] = 0, 0
            row = dict(d=1720000000000, X=-1, anchor=10000000, available=120000, expires=123455,
                       reverse_expires=281001, window="recent", Wait="1", Swap="1")
            grid = np.zeros((2, 2, 2, 2, 2, 180001), dtype=np.int16)
            result, data = account(row, a, b, h, l, grid)
            t, x = dense(np.column_stack(a))
            u, y = dense(np.column_stack(b))
            ref = audit_seconds(row["d"], t, x, u, y, row["anchor"], h, l)
            np.testing.assert_array_equal(data, ref)
            hit, info, reason = detail(-1, x, y, CLOCK < 123455, CLOCK < 281001)
            self.assertEqual(result["cause"], reason)
            for key in info:
                self.assertEqual(int(result[key]), int(info[key]), key)
            np.testing.assert_array_equal(grid[1, 1, 1, 1, 1].cumsum(), hit & (CLOCK < 123455))


if __name__ == "__main__":
    unittest.main()
