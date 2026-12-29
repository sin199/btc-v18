"""Ensure late quotes never get silently replaced with an official candle open."""
import unittest
import numpy as np
from .rank_pack import compact,pull,ORIGIN,M


class MinuteGrid(unittest.TestCase):
    def test_half_open(self):
        x=np.array([[ORIGIN,999900,3],[ORIGIN+M+9999,999920,1],[ORIGIN+2*M+10000,999910,3],[0,0,0]])
        q=compact(x)
        a,p=pull(q,ORIGIN+np.arange(4)*M)
        self.assertEqual(q["delay"].tolist(),[0,9999,10000,60000])
        self.assertEqual(a.tolist(),[ORIGIN,ORIGIN+M+9999,0,0])
        self.assertEqual(p.tolist(),[999900,999920,0,0])

    def test_wrong_minute(self):
        with self.assertRaises(ValueError):
            compact(np.array([[ORIGIN+M,1,1]]))
        with self.assertRaises(ValueError):
            pull(compact(np.array([[0,0,0]])),np.array([ORIGIN+1]))
