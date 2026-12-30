import unittest
import numpy as np
from .precise import cross


class TestCross(unittest.TestCase):
    def test_order_of_trades_within_millisecond(self):
        a = np.array([[42, 500, 50000], [43, 510, 49900], [44, 510, 50100]])
        self.assertEqual(cross(a, 50000), [43, 510, 49900, -1])
        a[1, -1] = 49901
        self.assertEqual(cross(a, 50000), [44, 510, 50100, 1])
        with self.assertRaises(ValueError):
            cross(a[:2], 50000)


if __name__ == "__main__":
    unittest.main()
