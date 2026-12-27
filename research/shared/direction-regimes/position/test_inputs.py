import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd

from near.inputs import MIN, DAY
from . import features
from .data import HEADER, decode
from .model import labels, fit, forecast


def snapshot(clock, oi="34567"):
    return ["2025-01-01 "+clock, "BTCUSDT", oi, "0", "1.1", "1.3", "0.7", "1.55"]


class Reader(unittest.TestCase):
    def test_order_duplicate_and_zero(self):
        rows = [HEADER, snapshot("00:15:00"), snapshot("00:00:00"), snapshot("00:10:00","0"),
                snapshot("00:00:00","104")]
        x, log = decode("2025-01-01", iter(rows))
        self.assertEqual(log[1:], [4,2,285,1,1,1])
        self.assertTrue(np.isnan(x[:3,0]).all())
        self.assertEqual(x[3,0], 34567)

    def test_wrong_symbol_grid_and_date(self):
        a = snapshot("00:00:00")
        a[1] = "ETHUSDT"
        for bad in [a, snapshot("00:04:00"), snapshot("00:00:01"), snapshot("00:00:00.100"),
                    ["2025-01-02 00:00:00"]+a[1:]]:
            with self.assertRaises(ValueError):
                decode("2025-01-01", iter([HEADER, bad]))


class Causality(unittest.TestCase):
    def setUp(self):
        self.bars = np.tile([10000,10015,9990,10001,8,3], (130,1))
        self.pos = np.ones((26,5))
        self.pos[18] = [2,2,3,4,5]
        self.batch = pd.DataFrame(dict(t=[100*MIN,102*MIN], O=[1,-1], orig=[7,-8]))

    def generate(self, lag=0):
        with patch.object(features,"ORIGIN",0), patch.object(features,"START",0):
            return features.features(self.bars, self.pos, self.batch, lag)

    def test_latest_allowed_and_side(self):
        x = self.generate()
        self.assertTrue(x["asof"].eq(90*MIN).all())
        np.testing.assert_allclose(x.oi, np.log(2))
        np.testing.assert_allclose(x.size_gap, [1/6,-1/6])
        np.testing.assert_allclose(x.oi_flow, np.log(2)*np.array([-.25,.25]))
        self.assertEqual(x.flow.tolist(),[-1,-1])
        self.assertEqual(x.gap.tolist(),[1,1])

    def test_future_values_have_no_effect(self):
        old = self.generate()
        self.bars[101:,:] = [5001,5500,4900,5002,555,170]
        self.pos[19:] = 1.e6
        new = self.generate()
        pd.testing.assert_series_equal(old.iloc[0], new.iloc[0])
        self.assertNotEqual(old.r1.iloc[1], new.r1.iloc[1])

    def test_one_missing_internal_row(self):
        self.pos[16,1] = np.nan
        normal, earlier = self.generate(), self.generate(15)
        self.assertEqual(normal.ok.sum(),0)
        self.assertEqual(earlier.ok.sum(),2)
        self.assertTrue(normal.flow.eq(-1).all())
        self.assertTrue(normal.gap.eq(0).all())

    def test_incomplete_market(self):
        self.bars[62,4:] = 0
        x = self.generate()
        self.assertTrue(x.ok.eq(0).all() and x.flow.eq(0).all() and x.metrics.eq(1).all())

    def test_does_not_wrap_negative_indices(self):
        self.batch["t"] = 35*MIN
        with self.assertRaises(ValueError):
            self.generate()


class Model(unittest.TestCase):
    def test_labels(self):
        z = pd.DataFrame({"O":[1,-1,-1,1,1],"E3":[1,1,-1,1,0],"E6":[1,1,-1,-1,1]})
        np.testing.assert_array_equal(labels(z), [[1,0],[0,1],[1,0],[0,0],[0,0]])

    def test_training_purge(self):
        rows = pd.DataFrame(dict(t=[0],block=[DAY+37*MIN],O=[1],E3=[1],E6=[1],ok=[1]))
        m = fit(rows, DAY+37*MIN)
        self.assertTrue(m["skip"])
        rows["t"] += 1
        with self.assertRaises(ValueError):
            fit(rows, DAY+37*MIN)

    def test_negative_logit_only(self):
        z = pd.DataFrame(np.zeros((3,len(features.ALL))),columns=features.ALL)
        z["strength"] = [-1, 0, 1]
        z["t"],z["asof"] = 2*DAY, 2*DAY-10*MIN
        z["ok"],z["O"] = [1,1,0], [-1,1,-1]
        m = dict(skip=False,last_close=DAY,lower=-2,upper=2,mean=0,scale=1,
                 C=[[0,1],[0,0]])
        u,s,d = forecast(z,m,"C")
        self.assertEqual(s.tolist(), [-100000000,0,0])
        self.assertEqual(d.tolist(), [1,1,-1])
        self.assertEqual(u.tolist(), [1,1,0])
        z.loc[0,"asof"] += MIN
        with self.assertRaises(ValueError):
            forecast(z,m,"C")
