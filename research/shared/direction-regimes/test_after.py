import unittest
import numpy as np
from market import MIN
from observe import first_passage, carrying


class Outcomes(unittest.TestCase):
    def test_boundary_and_ambiguous(self):
        hi = np.array([[1001,1002],[1000,1001],[1002,1003],[1000,1001]])
        lo = np.array([[999,998],[999,998],[999,998],[999,999]])
        step, side = first_passage(np.full(4,1000), hi, lo)
        self.assertEqual(step.tolist(), [1,1,0,-1])
        self.assertEqual(side.tolist(), [0,-1,1,0])

    def test_funding(self):
        mark = np.column_stack([np.arange(1440)*MIN,np.full(1440,100.)])
        mark[479,1] = 120.
        mark[959,1] = np.nan
        fee = np.column_stack([np.array([0,480,960])*MIN,np.array([0,.0001,-.0002])])
        t = np.array([450,451,480,930,960,1010])*MIN
        count, value = carrying(t,t+30*MIN,np.full(len(t),10000),fee,mark)
        self.assertEqual(count.tolist(), [1,1,0,1,0,0])
        np.testing.assert_allclose(value, [1.2,1.2,0.,np.nan,0.,0.])


if __name__ == '__main__':
    unittest.main()
