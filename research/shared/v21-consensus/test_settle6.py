"""Synthetic settlement tests with adversarial boundary prices and funding times."""
import math
import unittest

import numpy as np
import pandas as pd

from settle6 import price
from settle5 import price as daily

T = 1_704_067_200_000
H = 3_600_000
F = 300_000
WINDOWS = [(T,8), (T+8*H,8), (T+16*H,8), (T,24)]


class LoggedSlots(dict):
    def __init__(self, slots):
        super().__init__(slots)
        self.requested = []

    def get(self, key, default=None):
        self.requested.append(key)
        return super().get(key, default)


class TestSettlement(unittest.TestCase):
    def setUp(self):
        self.bars = pd.DataFrame(dict(t=T+np.arange(291)*F,o=130.,h=150.,l=80.,c=110.,v=1.))
        for k in (0,96,192):
            self.bars.loc[k+1, "o"] = 101.
            self.bars.loc[k+2, "o"] = 102.
            self.bars.loc[k+95, "c"] = 115.+k/96
        self.slots = {T:(.99, 100., "reported"), T+8*H:(.001, 100., "reported"),
                      T+16*H:(-.0002, 125., "mark_close"), T+24*H:(.0005, 120., "perp_close"),
                      T+32*H:(.99, 100., "reported")}

    def test_costs_and_exact_settlements(self):
        for (t, hours), y, amount, approx in zip(WINDOWS, [115.,116.,117.,117.],
                                                 [1000.,-250.,600.,1350.], [0,1,1,2]):
            for s in (1,-1):
                for delay, x in [(5,101.),(10,102.)]:
                    slots = LoggedSlots(self.slots)
                    r = price(self.bars, slots, np.int64(t), s, hours, delay)
                    self.assertEqual((r["status"],r["reason"]), ("fill","expiry"))
                    self.assertEqual((r["entry_ms"],r["exit_ms"]), (t+60000*delay,t+hours*H))
                    self.assertEqual((r["entry"],r["exit"]), (x,y))
                    self.assertEqual(slots.requested, [t+k*H for k in range(8,hours+1,8)])
                    self.assertEqual((r["approx_count"],r["missing_count"]), (approx,0))
                    self.assertAlmostEqual(r["funding"], -s*amount/x)
                    gross = s*10000*(y/x-1)
                    self.assertAlmostEqual(r["gross"], gross)
                    for fee, slip, key, full in [(5,2,"net","funded"),(10,5,"stress","stress_funded")]:
                        net = gross-(1+y/x)*(fee+slip)+gross*fee*slip/1e8
                        self.assertAlmostEqual(r[key], net)
                        self.assertAlmostEqual(r[full], net-s*amount/x)

    def test_daily_fields_unchanged(self):
        for s in (1,-1):
            for delay in (5,10):
                self.assertEqual(price(self.bars,self.slots,T,s,24,delay),
                                 daily(self.bars,self.slots,T,s,delay))

    def test_expiry_prefix_and_boundary_mutation(self):
        for t,hours in WINDOWS:
            end = t+hours*H
            ref = price(self.bars,self.slots,t,1,hours)
            truncated = self.bars[self.bars.t < end].copy()
            slots = {k:v for k,v in self.slots.items() if t<k<=end}
            self.assertEqual(price(truncated,slots,t,1,hours),ref)
            b = self.bars.copy()
            b.loc[(b.t>=end)|(b.t<=t),["o","c","v"]] = [500.,555.,0.]
            altered = dict(slots)
            for key in [t,end+8*H]:
                altered[key] = (99., 999., "reported")
            self.assertEqual(price(b,altered,t,1,hours),ref)
            pending = price(truncated.iloc[:-1],slots,t,1,hours)
            self.assertEqual(pending["reason"], "untradable_expiry")

    def test_missing_quote_and_zero_volume(self):
        for t,hours in WINDOWS:
            for ms,reason in [(t+F,"untradable_entry"),(t+hours*H-F,"untradable_expiry")]:
                b = self.bars.copy()
                b.loc[b.t==ms, "v"] = 0.
                for frame in [b,b[b.t!=ms]]:
                    r = price(frame,self.slots,t,-1,hours)
                    self.assertEqual((r["status"],r["reason"]), ("missing",reason))
                    self.assertEqual(r["exit_ms"], t+hours*H)
                    for field in ["entry","exit","gross","net","funding","funded","stress","stress_funded"]:
                        self.assertTrue(math.isnan(r[field]))

    def test_incomplete_funding_and_known_zero(self):
        for t,hours in WINDOWS:
            ref = price(self.bars,self.slots,t,1,hours)
            slots = self.slots.copy()
            del slots[t+hours*H]
            r = price(self.bars,slots,t,1,hours)
            self.assertEqual(r["missing_count"],1)
            for field in ["status","reason","entry","exit","gross","net","stress"]:
                self.assertEqual(ref[field],r[field])
            for field in ["funding","funded","stress_funded"]:
                self.assertTrue(math.isnan(r[field]))
            r = price(self.bars,{},t,1,hours)
            self.assertEqual(r["missing_count"],hours//8)
            zeros = {k:(0.,120.,"reported") for k in self.slots}
            r = price(self.bars,zeros,t,1,hours)
            self.assertEqual(r["funding"],0.)
            self.assertEqual(r["funded"],r["net"])

    def test_invalid_grids(self):
        cases = [(T+F,1,8,5),(T+8*H,1,24,5),(T+16*H,1,24,5),
                 (T,1,16,5),(T,0,8,5),(T,-1,24,15)]
        for args in cases:
            with self.assertRaises(ValueError):
                price(self.bars,self.slots,*args)


if __name__=="__main__":
    unittest.main()
