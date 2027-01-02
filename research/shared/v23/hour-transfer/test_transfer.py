import unittest
import numpy as np

from transfer import strong, signs, HOUR


class TestClock(unittest.TestCase):
    def test_history_does_not_include_current(self):
        p = np.full(2161, .5)
        p[:65] = .9
        p[-1] = .89
        self.assertFalse(strong(p)[0])
        p[-1] = .9
        self.assertTrue(strong(p)[0])

    def test_history_rolls_forward(self):
        p = np.full(2163, .5)
        p[:65] = .85
        p[2160:] = .6
        self.assertEqual(strong(p).tolist(), [False, True, True])
        p[-1] = .99
        self.assertFalse(strong(p)[0])

    def test_compare(self):
        self.assertEqual(signs(np.array([.49, .5, .51])).tolist(), [-1, -1, 1])

    def test_hour_stamp(self):
        t = np.array([HOUR-1, HOUR, 2*HOUR-1])
        self.assertEqual((t//HOUR*HOUR).tolist(), [0, HOUR, HOUR])
