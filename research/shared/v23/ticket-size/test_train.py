import unittest

import numpy as np

from predict import CUT, DAY, M, route, target, ridge, ticket


class Train(unittest.TestCase):
    def setUp(self):
        self.bar = np.zeros((66, 7), dtype=np.int64)
        self.bar[:, 4:] = [100, 50, 10]
        self.i = np.array([65])

    def test_volume_and_count_weights(self):
        self.bar[60:65, 4:] = [100, 0, 10]
        self.bar[64, 4:] = [400, 400, 10]
        actual = ticket(self.bar, self.i)
        # Last five volume-weighted flow=0, count-weighted=-3/5.
        np.testing.assert_array_equal(actual, np.round([[np.log(1.6), .6, .05]], 6))

    def test_equal_size_has_no_mix(self):
        self.bar[64, 4:] = [500, 500, 50]
        np.testing.assert_array_equal(ticket(self.bar, self.i), [[0., 0., 0.]])

    def test_feature_end(self):
        x = ticket(self.bar, self.i)
        self.bar[65] = 0
        np.testing.assert_array_equal(ticket(self.bar, self.i), x)
        with self.assertRaises(ValueError):
            ticket(self.bar, self.i-1)

    def test_bad_count_fallback(self):
        self.bar[0, 6] = 0
        self.assertTrue(np.isnan(ticket(self.bar, self.i)).all())
        self.assertEqual(route(-1, np.nan, -1), -1)

    def test_threshold_and_sides(self):
        side = np.array([-1, -1, 1, 1])
        z = np.array([.10, .1000000001, .9, -.9])
        np.testing.assert_array_equal(route(side, z, -1), [-1, 1, 1, 1])
        np.testing.assert_array_equal(route(side, z, 1), [-1, -1, -1, 1])
        np.testing.assert_array_equal(route(side, z, 0), [-1, 1, -1, 1])

    def test_target_sign_and_embargo(self):
        t = np.array([CUT[4]])
        x = np.full(36+(t[0]-CUT[0])//M, 100)
        x[-1] = 101
        self.assertEqual(target(t, -1, x, CUT[5])[0], .5)
        self.assertEqual(target(t, 1, x, CUT[5])[0], -.5)
        x[-4] = 0
        self.assertTrue(np.isnan(target(t, 1, x, CUT[5])[0]))
        with self.assertRaises(ValueError):
            target(t, 1, x, t[0]+7*DAY)

    def test_constant_feature_and_scaling(self):
        x = np.array([[5., 7.], [5., 9.]])
        y = np.array([-1., 1.])
        np.testing.assert_array_equal(ridge(x, y, x), np.round(y/1.1, 10))
