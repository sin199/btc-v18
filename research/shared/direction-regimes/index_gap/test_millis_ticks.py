import unittest
import numpy as np

from .millis_ticks import first,resolve,N


class Ticks(unittest.TestCase):
    def test_id_and_cutoff(self):
        at,px=first(np.array([10001,10001,10005]),np.array([22,21,20]),np.array([1,2,10001,10002,10006]))
        self.assertEqual(at.tolist(),[0,10001,10001,10005,0])
        self.assertEqual(px.tolist(),[0,22,22,20,0])

    def test_feasible_simultaneously(self):
        # Exactly 1 ms with a price gain. Independent lows and highs overstate both signs.
        edges=[(180000,100),(180001,95),(180002,102),(360000,100)]
        final=[(1980000,100),(1980001,96),(1980002,101),(2160000,100)]
        result,whole=resolve(0,[(u,p,False,0) for u,p in edges+final])
        self.assertEqual((result["higher_ms"],result["lower_ms"],result["flat_ms"]),(1,1,10001))
        self.assertEqual((result["low"],result["high"]),(-1,1))
        self.assertEqual(result["valid_ms"],10003)
        self.assertEqual(whole[-1].tolist(),[360000,100,2160000,100])
        self.assertEqual(whole[1].tolist(),[0,0,0,0])
        self.assertEqual(len(whole),N//1000+1)
