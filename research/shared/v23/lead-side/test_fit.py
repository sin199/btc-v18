import unittest
from fit import CUTS, M, START, features, labels, np, regress, schedule


class TestFit(unittest.TestCase):
    def test_right_edge_excluded(self):
        bars = np.tile([1000, 1000, 1000, 1000, 100, 50, 1], (242, 1))
        t = np.array([START+241*M])
        self.assertTrue((features(bars, bars, t) == 0).all())
        spot = bars.copy()
        spot[241] = 0
        self.assertTrue((features(bars, spot, t) == 0).all())
        spot[240, 3] = spot[240, 1] = 1001
        z = features(bars, spot, t)[0]
        self.assertEqual([z[0], z[15], z[16], z[30]], [0, 10, 1, 10])
        spot[0] = 0
        self.assertTrue(np.isnan(features(bars, spot, t)).all())

    def test_lags_and_zero_price(self):
        price = np.full(36, 100)
        price[32] = 99
        price[35] = 101
        t = np.array([CUTS[0]])
        self.assertEqual(labels(price, t).tolist(), [[-1, 1]])
        price[2], price[5] = 0, 101
        y = labels(price, t)
        self.assertTrue(np.isnan(y[0, 0]))
        self.assertEqual(y[0, 1], 0)

    def test_no_intercept_and_mirror(self):
        z = np.array([[1., 1.], [2., 3.], [1., 2.]])
        y = np.array([[1., 0.], [-1., 1.], [1., -1.]])
        pred, _, _ = regress(z, y, np.array([[1., 2.], [0., 0.], [-1., -2.]]))
        self.assertTrue(np.allclose(pred[0], -pred[2]))
        self.assertEqual(pred[1].tolist(), [0., 0.])

    def test_fixed_schedule(self):
        self.assertEqual(schedule().columns.tolist(), ['t', 'block'])


if __name__ == '__main__':
    unittest.main()
