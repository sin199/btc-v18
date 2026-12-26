import unittest
import numpy as np
from spot.prints.settlement_v2 import combine


class MonthBoundary(unittest.TestCase):
    def test_midnight(self):
        t = 1733011200000
        inputs = np.array([t-1800000, t, t+27000000])
        before = {'mark': np.array([[t-60000, 101.]]), 'fee': np.array([[t-28800000, .0005]])}
        after = {'mark': np.array([[t, 222.], [t+28740000, 105.]]),
                 'fee': np.array([[t, .001], [t+28800000, -.0002]])}
        flag, amount = combine(inputs, [('Nov', before), ('Dec', after)])
        np.testing.assert_array_equal(flag, [1, 0, 1])
        np.testing.assert_allclose(amount, [.101, 0, -.021])
        with self.assertRaises(ValueError):
            combine(inputs, [('Dec', after)])
        with self.assertRaises(ValueError):
            combine(inputs, [('Nov', before), ('Dec', after), ('Dec', after)])


if __name__ == '__main__':
    unittest.main()
