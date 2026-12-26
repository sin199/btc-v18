import unittest

import numpy as np
from spot.mismatch.windows import tail_violations
from spot.mismatch.fetch import pairs, url


class Guard(unittest.TestCase):
    def setUp(self):
        self.full = np.array([100, 110, 90, 103, 30, 19, 23])
        self.start = np.array([100, 108, 95, 106, 19, 11, 12])

    def test_partial_is_not_full(self):
        self.assertFalse(tail_violations(self.start, self.full).any())
        self.assertFalse(tail_violations(self.full, self.full).any())
        self.assertFalse(tail_violations(self.full*0, self.full).any())
        for i, bad in enumerate([101,111,89,111,23,20,24]):
            x = self.start.copy()
            x[i] = bad
            self.assertTrue(tail_violations(x, self.full)[i])

    def test_same_record_count(self):
        x = self.full.copy()
        x[3] -= 1
        self.assertTrue(tail_violations(x,self.full)[3])

    def test_placebos(self):
        pairs_found = list(pairs())
        self.assertEqual(7, len(pairs_found))
        self.assertEqual(14, len({day for pair in pairs_found for day in pair}))
        self.assertTrue(all(x[:7] == y[:7] for x,y in pairs_found))
        with self.assertRaises(ValueError):
            url('2026-12-01','trades')
