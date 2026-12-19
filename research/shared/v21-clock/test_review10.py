"""A threshold touch is observable only after a traded close following entry."""
import unittest
import numpy as np
from review10 import first_adverse


class Adverse(unittest.TestCase):
    def setUp(self):
        self.path = np.tile([100.,1.],(96,1))

    def test_boundary(self):
        for i in (1,47,48,95):
            with self.subTest(i=i):
                p = self.path.copy()
                p[i,0] = 110.
                self.assertEqual(first_adverse(p,100.,10.),
                                 ("by_U" if i<=47 else "after_U",i*5))

    def test_preentry_and_no_volume(self):
        self.path[0,0] = 135.
        self.path[2] = (120.,0.)
        self.path[4,0] = 50.
        self.assertEqual(first_adverse(self.path,100.,10.),("never",None))

    def test_earliest_hit(self):
        self.path[[10,48,52],0] = [110.1,130.,120.]
        self.assertEqual(first_adverse(self.path,100.,10.),("by_U",50))
