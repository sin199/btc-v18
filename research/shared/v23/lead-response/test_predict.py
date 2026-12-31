import unittest

from predict import M, START, CUTS, labels, make_features, nearest, np, side


class Boundary(unittest.TestCase):
    def setUp(self):
        p = np.arange(100, 200)
        self.a = np.column_stack((p, p+3, p-1, p+1, p*0+10, p*0+3, p*0+1))

    def evaluate(self, tape):
        return make_features(self.a, tape, np.array([START+70*M]))

    def test_closed_only(self):
        g, x = self.evaluate(self.a)
        self.assertEqual(g[0], 1)
        self.assertEqual(x[0, 0], round((170/165-1)*1e4, 6))
        other = self.a.copy()
        other[71:] = 0
        np.testing.assert_array_equal(x, self.evaluate(other)[1])
        other[70, 3] += 1
        y = self.evaluate(other)[1]
        np.testing.assert_array_equal(x[:, :12], y[:, :12])
        self.assertNotEqual(x[0, 16], y[0, 16])

    def test_missing(self):
        other = self.a.copy()
        other[9, 4] = 0
        self.assertTrue(np.isnan(self.evaluate(other)[1]).all())

    def test_tie(self):
        ix, radius = nearest(np.array([2., 1., 2., 2.-1e-10]), 3)
        self.assertEqual(ix.tolist(), [1, 0, 2])
        self.assertEqual(radius, 2)
        self.assertEqual(side([-1, 1], 1), -1)
        self.assertEqual(side([-1, 1], -1), 1)

    def test_wait_plus_delay(self):
        a = np.ones(40, dtype=int)*100
        a[[3, 6, 33, 36]] = [80, 90, 81, 89]
        t = np.array([CUTS[0]])
        self.assertEqual(labels(a, t).tolist(), [[1, -1]])
        a[33] = 0
        self.assertTrue(np.isnan(labels(a, t)[0, 0]))


if __name__ == '__main__':
    unittest.main()
