"""Integer threshold tests for fabricated 37-minute training paths only."""
import unittest
import numpy as np
from .learn import first_goal


class Target(unittest.TestCase):
    def setUp(self):
        self.bars = np.full((38,7),1_000_000,np.int64)
        self.t = np.array([1])

    def runat(self,k):
        return int(first_goal(self.bars,self.t,k)[0])

    def test_first_minute_and_both_signs(self):
        for delay in (3,6):
            for side,col in ((-1,2),(1,1)):
                for step,wanted in ((4,0),(5,side),(29,side),(30,0)):
                    self.setUp()
                    self.bars[1+delay+step,col] += side*2000
                    self.assertEqual(self.runat(delay),wanted)

    def test_tie_and_first_hit(self):
        self.bars[12,1] += 2000
        self.bars[12,2] -= 2000
        self.assertEqual((self.runat(3),self.runat(6)),(0,0))
        self.bars[12,1] -= 1
        self.bars[13,1] += 2000
        self.assertEqual((self.runat(3),self.runat(6)),(-1,-1))

    def test_already_moved(self):
        self.bars[12,1] += 2000
        self.bars[1,2] -= 2000
        self.assertEqual((self.runat(3),self.runat(6)),(0,0))

    def test_no_terminal_dependency_and_no_future(self):
        self.bars[17,1] += 2001
        self.bars[34,0] -= 6000
        self.bars[37,0] += 5000
        self.assertEqual((self.runat(3),self.runat(6)),(1,1))
        with self.assertRaises(ValueError):
            first_goal(self.bars[:-1],self.t,6)
