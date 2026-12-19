"""Synthetic clock alignment, funding and causal four-hour peak checks."""
import math
import unittest

import numpy as np

from price10 import prices, profitable_peak

SLOT = (.001,120., "reported")


def path():
    a = np.tile([99.,140.,70.,100.,1.], (144,1))
    a[1,0],a[49,0],a[50,0] = 100.,104.,102.
    a[95,3],a[143,3] = 110.,115.
    return a


class TestPrices(unittest.TestCase):
    def test_clocks_and_cashflows(self):
        expected = {"early":(1,95,100.,110.),"wait":(49,95,104.,110.),
                    "late":(49,143,104.,115.),"delay":(50,143,102.,115.),
                    "cut":(1,49,100.,104.)}
        for s in (1,-1):
            rows = prices(path(),s,SLOT,2.)
            self.assertEqual(set(rows), set(expected))
            for name,(a,b,x,y) in expected.items():
                r = rows[name]
                self.assertEqual((r["entry_i"],r["exit_i"],r["entry"],r["exit"]), (a,b,x,y))
                self.assertEqual(r["status"],"fill")
                gross = s*10000*(y/x-1)
                payment = 0. if name=="cut" else -s*1200/x
                net = gross-7*(1+y/x)+gross*10/1e8
                stress = gross-15*(1+y/x)+gross*50/1e8
                self.assertAlmostEqual(r["gross"],gross)
                self.assertAlmostEqual(r["funding"],payment)
                self.assertAlmostEqual(r["net"],net)
                self.assertAlmostEqual(r["funded"],net+payment)
                self.assertAlmostEqual(r["stress_funded"],stress+payment)

    def test_missing_only_when_assigned_boundary_unusable(self):
        for j,col,affected in [(1,0,{"early","cut"}),(49,0,{"wait","late","cut"}),
                               (50,0,{"delay"}),(95,3,{"early","wait"}),
                               (143,3,{"late","delay"})]:
            for field,bad in [(4,0.),(4,np.nan),(col,0.),(col,np.inf)]:
                a = path()
                a[j,field] = bad
                for name,row in prices(a,1,SLOT,2.).items():
                    self.assertEqual(row["status"],"missing" if name in affected else "fill")
                    for key in ("entry","exit","gross","net","funding","funded","stress_funded"):
                        self.assertEqual(math.isnan(row[key]),name in affected)

    def test_missing_funding_preserves_prices_and_cut(self):
        base = prices(path(),-1,SLOT,2.)
        for slot in [None,(np.nan,120.,"reported"),(.001,0.,"reported"),(.001,120.,"missing")]:
            rows = prices(path(),-1,slot,2.)
            self.assertEqual(rows["cut"],base["cut"])
            for name in ("early","wait","late","delay"):
                self.assertEqual(rows[name]["status"],"fill")
                self.assertEqual(rows[name]["net"],base[name]["net"])
                for key in ("funding","funded","stress_funded"):
                    self.assertTrue(math.isnan(rows[name][key]))

    def test_peak_uses_only_traded_closes_including_both_boundaries(self):
        for s in (1,-1):
            a = path()
            a[[0,48,49],3] = 100+20*s
            self.assertFalse(profitable_peak(a,s,2.))
            for j in (1,23,47):
                b = a.copy()
                b[j,3] = 100+s*(2-1e-7)
                self.assertFalse(profitable_peak(b,s,2.))
                b[j,3] = 100+s*(2-1e-9)
                self.assertTrue(profitable_peak(b,s,2.))
                self.assertTrue(profitable_peak(b[:48],s,2.))
                b[j,4] = 0
                self.assertFalse(profitable_peak(b,s,2.))
            a[47,3] = 100+2*s
            a[1,4] = 0
            self.assertFalse(profitable_peak(a,s,2.))

    def test_no_lookahead_or_peak_gating(self):
        a = path()
        original = a.copy()
        ref = prices(a,1,SLOT,2.)
        np.testing.assert_array_equal(a,original)
        a[20,3] = 120.
        self.assertTrue(profitable_peak(a,1,2.))
        self.assertEqual(prices(a,1,SLOT,2.),ref)
        a[96:,4] = 0.
        for key in ("cut","early","wait"):
            self.assertEqual(prices(a,1,SLOT,2.)[key],ref[key])
        a[50:,4] = 0.
        self.assertEqual(prices(a,1,None,2.)["cut"],ref["cut"])

    def test_invalid_requests(self):
        a = path()
        with self.assertRaises(ValueError):
            prices(a[:-1],1,SLOT,2.)
        with self.assertRaises(ValueError):
            profitable_peak(a[:47],1,2.)
        for side,atr in [(0,2.),(-1,np.nan),(1,-1.)]:
            with self.assertRaises(ValueError):
                prices(a,side,SLOT,atr)
            with self.assertRaises(ValueError):
                profitable_peak(a,side,atr)


if __name__=="__main__":
    unittest.main()
