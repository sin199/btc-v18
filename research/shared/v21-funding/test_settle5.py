"""Synthetic time, fee, and missing-data checks for the daily settlement ledger."""
import math
import unittest

import numpy as np
import pandas as pd

from settle5 import price

T = 1_704_067_200_000
H = 3_600_000
F = 300_000


class TestSettlement(unittest.TestCase):
    def setUp(self):
        # Include both an earlier row and a later day with distinct boundary prices.
        self.bars = pd.DataFrame(dict(t=T+np.arange(-1,290)*F,o=110.,h=140.,l=90.,c=109.,v=1.))
        self.bars.loc[2, "o"] = 100.
        self.bars.loc[3, "o"] = 102.
        self.bars.loc[288, "c"] = 120.
        self.bars.loc[289, "o"] = 133.
        self.slots = {T:(.99, 100., "reported"), T+8*H:(.001, 100., "reported"),
                      T+16*H:(-.0002, 125., "mark_close"), T+24*H:(.0005, 120., "perp_close"),
                      T+32*H:(.99, 100., "reported")}

    def test_two_sides_and_entry_delays(self):
        for side in (1,-1):
            for delay, x in ((5,100.),(10,102.)):
                r = price(self.bars, self.slots, np.int64(T), side, delay)
                self.assertEqual((r["status"],r["reason"]),("fill","expiry"))
                self.assertEqual((r["entry_ms"],r["exit_ms"]),(T+delay*60000,T+24*H))
                self.assertEqual((r["entry"],r["exit"]),(x,120.))
                self.assertEqual((r["approx_count"],r["missing_count"]),(2,0))
                self.assertAlmostEqual(r["funding"],-side*1350/x)
                ratio = 120/x
                gross = side*10000*(ratio-1)
                self.assertAlmostEqual(r["gross"],gross)
                for fee, slip, key, full in [(5,2,"net","funded"),(10,5,"stress","stress_funded")]:
                    # Expand the two fill costs independently of the simulator.
                    expected = gross-(1+ratio)*(fee+slip)+gross*fee*slip/100000000
                    self.assertAlmostEqual(r[key],expected)
                    self.assertAlmostEqual(r[full],expected-side*1350/x)

    def test_no_post_expiry_dependency(self):
        ref = price(self.bars,self.slots,T,1)
        window = self.bars.iloc[2:289]
        slots = {k:v for k,v in self.slots.items() if T<k<=T+24*H}
        self.assertEqual(price(window,slots,T,1),ref)
        self.assertEqual(price(window,slots,T,-1)["funding"],-ref["funding"])

    def test_missing_quote_or_zero_volume_cannot_fill(self):
        for j, reason in [(2,"untradable_entry"), (288,"untradable_expiry")]:
            for b in (self.bars.drop(j), self.bars.copy()):
                if j in b.index:
                    b.loc[j, "v"] = 0.
                r = price(b,self.slots,T,-1)
                self.assertEqual((r["status"],r["reason"]),("missing",reason))
                self.assertEqual(r["exit_ms"],T+24*H)
                for key in ("entry","exit","gross","net","stress","funding","funded","stress_funded"):
                    self.assertTrue(math.isnan(r[key]))

    def test_zero_rate_and_interior_zero_volume_are_valid(self):
        slots = {T+n*H:(0.,100.,"reported") for n in (8,16,24)}
        self.bars.loc[100, "v"] = 0.
        r = price(self.bars,slots,T,1)
        self.assertEqual(r["funding"],0.)
        self.assertEqual(r["net"],r["funded"])
        self.assertEqual(r["stress"],r["stress_funded"])
        self.assertEqual(r["approx_count"],0)

    def test_missing_funding_preserves_known_prices_and_costs(self):
        ref = price(self.bars,self.slots,T,1)
        for replacement in [None,(None,120.,"reported"),(np.nan,120.,"reported"),
                            (.0005,np.nan,"perp_close"),(.0005,0.,"reported")]:
            slots = self.slots.copy()
            if replacement is None:
                del slots[T+24*H]
            else:
                slots[T+24*H] = replacement
            r = price(self.bars,slots,T,1)
            for key in ("status","entry","exit","gross","net","stress"):
                self.assertEqual(r[key],ref[key])
            self.assertEqual((r["approx_count"],r["missing_count"]),(1,1))
            for key in ("funding","funded","stress_funded"):
                self.assertTrue(math.isnan(r[key]))

    def test_reject_invalid_request(self):
        for t,side,delay in [(T+F,1,5),(T,0,5),(T,-1,15)]:
            with self.assertRaises(ValueError):
                price(self.bars,self.slots,t,side,delay)


if __name__=="__main__":
    unittest.main()
