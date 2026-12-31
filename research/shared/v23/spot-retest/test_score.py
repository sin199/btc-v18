import unittest

import numpy as np
import pandas as pd

from data import CUT, M
from score import coverage, path


class Delivery(unittest.TestCase):
    def setUp(self):
        self.t = int(CUT[0]+M)
        self.i = 3
        self.ms = np.full(40, 500)
        self.price = np.full(40, 10000)
        self.price[33] = 10030
        self.bars = np.tile([10000, 10010, 9990, 10000, 1, 1, 1], (40, 1))
        self.bars[8, 1] = 10020
        self.bad = np.zeros(40, bool)
        self.fees = (self.t + M*np.array([2, 32, 32]) + np.array([500, 500, 501]),
                     np.array([11., 2., 99.]))

    def value(self, sign=1):
        return path(self.t, sign, 2, self.bars, (self.price, self.ms, self.bad), self.fees)

    def test_fee_interval(self):
        p = self.value()
        self.assertEqual((p["events"], p["funding"], p["net14"], p["net30"]), (1, 2, 14, -2))
        self.assertEqual(self.value(-1)["net14"], -42)

    def test_five_minute_boundary_and_double(self):
        self.assertEqual(self.value()["strict"], 1)
        self.ms[8] -= 1
        self.assertEqual(self.value()["strict"], 0)
        self.assertEqual(self.value()["state"], "uncertain")
        self.bars[8, 2] = 9980
        self.assertEqual(self.value()["state"], "double")
        self.assertEqual(self.value()["strict"], 0)

    def test_pre_move_or_gap(self):
        self.bars[1, 2] = 9980
        self.assertEqual(self.value()["fresh"], 0)
        self.bars[1, 2] += 1
        self.price[3] = 10020
        self.assertEqual(self.value()["fresh"], 0)

    def test_path_and_no_price(self):
        self.bad[9] = True
        self.assertEqual(self.value()["strict"], 0)
        self.price[33] = 0
        self.assertEqual(self.value()["hit"], 0)
        self.assertTrue(np.isnan(self.value()["net14"]))

    def test_wave_window(self):
        sel = pd.DataFrame({"t": [0], "side": [1]})
        wave = pd.DataFrame(dict(touch=M*np.array([6, 7, 31, 32]),
                                 side=[1, 1, -1, 1], anchor=[0]*4))
        self.assertEqual(coverage(sel, wave, 2),
                         dict(waves=4, caught=1, late=1, wrong=1, silent=2))


if __name__ == "__main__":
    unittest.main()
