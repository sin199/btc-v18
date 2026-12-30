from unittest import TestCase
import numpy as np
from .clock import process, rank, START_ID, RECENT_ID, LOOKBACK


class Trigger(TestCase):
    def test_ties(self):
        ids = np.array([0, 5, 10, LOOKBACK, LOOKBACK+5])
        n, ge = rank(ids, np.array([-5, 5, 8, 5, -5]))
        self.assertEqual(n.tolist(), [0, 1, 2, 3, 3])
        self.assertEqual(ge.tolist(), [0, 1, 0, 3, 3])

    def test_gates(self):
        ids = START_ID+1+np.arange(9)*5
        z = np.arange(9)
        n, g = np.full(9, 4096), np.full(9, 119)
        valid, narrow, ready, active = np.ones((4, 9), bool)
        valid[1] = narrow[2] = ready[3] = active[4] = False
        n[5], g[6] = 4095, 120
        v = process(ids, z, n, g, valid, narrow, ready, active)
        self.assertEqual(v.tolist(), ["flat", "bar", "range", "position", "price", "warmup",
                                      "rank", "send", "cool"])
        np.testing.assert_array_equal(v, process(ids, -z, n, g, valid, narrow, ready, active))

    def test_carry(self):
        ids = RECENT_ID+np.array([-59, -39, -4, 1, 56, 61])
        yes = np.ones(len(ids), bool)
        v = process(ids, yes*1, yes*4096, yes*0, yes, yes, yes, yes)
        self.assertEqual(v.tolist(), ["send", "edge", "edge", "send", "cool", "send"])
