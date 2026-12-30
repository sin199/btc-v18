import unittest
import numpy as np

from .selectivity import band


class TestSelectivity(unittest.TestCase):
    def test_no_reference(self):
        for n in (0, 1, 39):
            count, label = band(np.arange(n), [-999])
            self.assertEqual(label.tolist(), ["cold"])

    def test_strict_quartile_ties_and_sign(self):
        ref = np.arange(1, 41)
        for side in (1, -1):
            counts, labels = band(ref*side, [30*side, 31*side, 32*side, 40*side, 41*side])
            self.assertEqual(counts.tolist(), [11, 10, 9, 1, 0])
            self.assertEqual(labels.tolist(), ["ordinary", "ordinary", "strong", "strong", "strong"])
        self.assertEqual(band([7]*42, [7, 8])[1].tolist(), ["ordinary", "strong"])

    def test_never_reorder_reference(self):
        orig = np.arange(50, 0, -1)
        band(orig, [2])
        self.assertEqual(orig.tolist(), list(range(50, 0, -1)))
