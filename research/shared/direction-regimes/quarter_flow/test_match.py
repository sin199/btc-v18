import unittest
import numpy as np
from .match import close, search, rounded
from .receipts import M, DAY


class TestMatch(unittest.TestCase):
    def test_ties_and_gap(self):
        self.assertEqual(rounded(1, 2000000), 0)
        self.assertEqual(rounded(3, 2000000), 2)
        self.assertFalse(close([300*M], 360*M))
        self.assertFalse(close([420*M], 360*M))
        self.assertTrue(close([301*M], 360*M))

    def test_previous_only_nearest_and_exclusions(self):
        x = 80*DAY+6*M
        now = np.zeros(4, dtype=int)
        y = x-7*DAY
        points = {y-10*M: now, y: now, y-7*DAY: now, y+5*M: now}
        values = points.__getitem__
        used = []
        self.assertEqual(search(x, now, 0, points, values, [], used, True)[0], y+5*M)
        self.assertEqual(search(x, now, 0, points, values, [], used, True)[0], y-7*DAY)
        self.assertEqual(search(x, now, 0, points, values, [], used, True)[0], 0)
        self.assertEqual(search(x, now, 0, points, values, [], [], False)[0], y)
        self.assertEqual(search(x, now, y-DAY, points, values, [y+30*M], [], True)[0], 0)
        self.assertEqual(search(x, now, y-DAY, {y-10*M}, values, [], [], True)[0], 0)

    def test_caliper(self):
        x = 50*DAY+6*M
        y = x-7*DAY
        points = {y: np.array([500, 2000, 1000, 7500])}
        at = np.zeros(4, dtype=int)
        self.assertEqual(search(x, at, 0, points, points.get, [], [], True)[:2], [y, 120000])
        points[y][1] += 1
        self.assertEqual(search(x, at, 0, points, points.get, [], [], True)[0], 0)


if __name__ == "__main__":
    unittest.main()
