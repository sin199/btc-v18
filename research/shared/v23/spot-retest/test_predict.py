import unittest
import numpy as np
import pandas as pd
from data import CUT, DAY
from predict import triggers, features, spaced, targets, model


class Selection(unittest.TestCase):
    def setUp(self):
        self.x = np.tile([10000, 10010, 9970, 10000, 50, 25, 1], (70, 1))
        self.x[60, 3] = 9980
        self.x[61, 2] = 9969
        self.i = np.array([66])

    def side(self):
        return triggers(self.x, self.x, self.i)[0][0]

    def test_boundaries(self):
        self.assertEqual(self.side(), 1)
        self.x[60, 3] = 9981
        self.assertEqual(self.side(), 0)
        self.x[60, 3] = 9980
        self.x[61, 2] = 9970
        self.assertEqual(self.side(), 0)
        self.x[61, 2] = 9969
        self.x[62, 1] = 10011
        self.assertEqual(self.side(), 0)
        self.x[62, 1] = 10010
        self.x[65, 3] = 9970
        self.assertEqual(self.side(), 0)

    def test_mirror_and_missing(self):
        self.x[:, 1:4] = 20000-self.x[:, [2, 1, 3]]
        self.assertEqual(self.side(), -1)
        spot = self.x.copy()
        spot[0, 4] = 0
        self.assertEqual(triggers(self.x, spot, self.i)[0][0], 0)

    def test_future_features(self):
        s = np.array([self.side()])
        before = features(self.x, self.i, s)
        self.x[66:] = 0
        self.assertEqual(self.side(), 1)
        np.testing.assert_array_equal(before, features(self.x, self.i, s))

    def test_isolation(self):
        t = CUT[4]-7*DAY
        with self.assertRaisesRegex(ValueError, "embargo"):
            targets(pd.DataFrame(dict(t=[t], side=[1])), np.zeros(1), CUT[4])
        q = pd.DataFrame(dict(t=[CUT[0]], side=[1]))
        p = np.ones(36)
        p[32] = 2
        self.assertEqual(targets(q, p, CUT[4])[0], 0.5)
        p[5] = 0
        self.assertTrue(np.isnan(targets(q, p, CUT[4])[0]))

    def test_cooldown(self):
        np.testing.assert_array_equal(spaced(np.array([0, 55, 60, 80, 119, 120]),
                                             np.array([1, -1, -1, 0, 1, 1])), [0, 2, 5])

    def test_constant(self):
        x = np.ones((20, 3))
        a, b, _ = model(x, np.full(20, .5), x[:3])
        self.assertTrue((a == .5).all() and (b == .5).all())


if __name__ == "__main__":
    unittest.main()
