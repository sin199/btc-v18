import unittest
import numpy as np
from .compare import twice


class Rank(unittest.TestCase):
    def test_ties(self):
        scores=np.array([1,2,2,3])
        yes=np.array([False,False,True,True])
        self.assertEqual(twice(scores,yes),7)
        self.assertEqual(twice(scores,~yes),1)
        self.assertEqual(twice(scores*0,yes),4)

    def test_empty_cells(self):
        for n in [0,1,2]:
            self.assertEqual(twice(np.ones(n),np.ones(n,bool)),0)
