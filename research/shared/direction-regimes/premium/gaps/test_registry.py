import unittest
import numpy as np

from .registry import ten_seconds


class Boundary(unittest.TestCase):
    def test_left_closed_and_right_open(self):
        t=np.array([1000,1000,15000,51001])
        p=np.array([100,101,110,120])
        self.assertEqual(ten_seconds(t,p,1000),(1000,100))
        self.assertEqual(ten_seconds(t,p,5000),(0,0))
        self.assertEqual(ten_seconds(t,p,5001),(15000,110))
        self.assertEqual(ten_seconds(t,p,52000),(0,0))
