"""Boundary tests only, not market evidence."""
import unittest
import numpy as np
from .choose import DAY,M,signed,walk


class Check(unittest.TestCase):
    def test_both_sides_half_even(self):
        for delta,expected in [(0,0),(1,0),(3,2),(5,2),(7,4)]:
            for side in (-1,1):
                self.assertEqual(signed(200000000,200000000+delta*side),-expected*side)

    def test_count_cooldown_and_inclusive_history(self):
        first = 160*DAY
        past = np.r_[first-120*DAY,first-DAY+M*np.arange(99)]
        t = np.r_[past,first,first+59*M,first+60*M]
        x = np.r_[np.ones(100,int),10,20,30]
        rows,limit = walk(t,x,first,0)
        self.assertEqual([z[3] for z in rows],["send","cooldown","send"])
        self.assertEqual([z[1] for z in rows],[100,100,101])
        self.assertEqual(limit,first+120*M)

    def test_equal_scores_and_short_history(self):
        t = 160*DAY+np.arange(103)*M
        scores = np.r_[np.repeat(-10,48),np.repeat(-1,52),-10,1,0]
        rows,_ = walk(t,scores,t[100],0)
        self.assertEqual([z[3] for z in rows],["rank","short_history","flat"])
        self.assertEqual(rows[0][2],48)
