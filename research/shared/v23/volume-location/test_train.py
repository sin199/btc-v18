import unittest

import numpy as np

from predict import profile, route, ridge, target, M, DAY, CUT


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tape = np.array([[99, 99, 99, 99, 6, 6, 0],
                              [101, 101, 101, 101, 2, 0, 0],
                              [100, 100, 100, 100, 2, 1, 0],
                              [999, 999, 999, 999, 999, 0, 0]])

    def test_weight_difference(self):
        expected = [[0., 0., .666667, 40., .4, .133333]]
        np.testing.assert_array_equal(profile(self.tape, np.array([3]), 3), expected)

    def test_change_unseen_bar(self):
        expected = profile(self.tape, np.array([3]), 3)
        self.tape[3] = 0
        np.testing.assert_array_equal(profile(self.tape, np.array([3]), 3), expected)

    def test_equal_volume(self):
        self.tape[:, 4] = 6
        self.assertTrue((profile(self.tape, np.array([3]), 3)[0, 3:] == 0).all())

    def test_missing_window_and_ties(self):
        self.tape[0, 4] = 0
        self.assertTrue(np.isnan(profile(self.tape, np.array([3]), 3)).all())
        np.testing.assert_array_equal(route(np.array([np.nan, 0., .5, -.5]),
                                            np.array([1, -1, -1, 1])), [1, -1, 1, -1])
        with self.assertRaises(ValueError):
            profile(self.tape, np.array([2]), 3)

    def test_labels(self):
        p = np.full(36, 100)
        p[32] = 101
        t = np.array([CUT[0]])
        self.assertEqual(target(t, p, CUT[1])[0], .5)
        p[35] = 99
        self.assertEqual(target(t, p, CUT[1])[0], 0)
        p[5] = 0
        self.assertTrue(np.isnan(target(t, p, CUT[1])[0]))
        with self.assertRaises(ValueError):
            target(t, p, CUT[0]+7*DAY)
        with self.assertRaises(ValueError):
            target(t-M, p, CUT[1])

    def test_fit(self):
        x = np.array([[5., 7.], [5., 9.]])
        y = np.array([-1., 1.])
        np.testing.assert_array_equal(ridge(x, y, x), np.round(y/1.1, 10))
