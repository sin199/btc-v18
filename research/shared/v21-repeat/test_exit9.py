"""Synthetic timing, stop, protection and settlement tests for round nine."""
import math
import unittest

import numpy as np

from exit9 import evaluate

SLOT = (.001, 120., "reported")
RULES = ("base","delay","fail","protect","both")


def path(s, gain=0., peak=0.):
    # Wide wicks cross all thresholds. Only the closes should matter.
    a = np.tile([100.,130.,70.,100.,1.], (96,1))
    a[0,3] = 100+20*s
    a[2,0] = 100+s
    a[30,3] = 100+peak*s
    a[47,3] = 100+gain*s
    a[48,3] = 100-20*s
    a[49,0] = 100+2*s
    a[95,3] = 100+3*s
    return a


class TestExit9(unittest.TestCase):
    def test_mirrored_thresholds_and_priority(self):
        for s in (1,-1):
            for gain, peak, fail, protect in [
                    (0.,0.,False,False), (-2.,0.,True,False),
                    (-2.+1e-9,2.,True,True), (-2.+1e-6,0.,False,False),
                    (1.,2.,False,True), (1.+1e-9,2.,False,True),
                    (1.+1e-6,2.,False,False), (0.,2.-1e-9,False,True),
                    (0.,2.-1e-6,False,False), (-1.,4.,False,True)]:
                r = evaluate(path(s,gain,peak),s,2.,96,SLOT)
                self.assertEqual(set(r),set(RULES))
                self.assertEqual(r["fail"]["reason"],"fail" if fail else "expiry")
                self.assertEqual(r["protect"]["reason"],"protect" if protect else "expiry")
                self.assertEqual(r["both"],r["fail" if fail else "protect"])
                for name,row in r.items():
                    early = (name in ("fail","both") and fail) or (name in ("protect","both") and protect)
                    self.assertEqual(row["exit_i"],49 if early else 95)
                    self.assertEqual(row["exit"],100+s*(2 if early else 3))

    def test_clock_and_cashflows(self):
        for s in (1,-1):
            for due in (48,96):
                r = evaluate(path(s,-3.,4.),s,2.,due,SLOT)
                for name,row in r.items():
                    early = name not in ("base","delay")
                    x = 100+s if name=="delay" else 100
                    y = 100+s*(2 if early else 3)
                    self.assertEqual(row["entry_i"],2 if name=="delay" else 1)
                    self.assertEqual((row["entry"],row["exit"]),(x,y))
                    funding = -s*1200/x if due==48 or not early else 0.
                    self.assertAlmostEqual(row["funding"],funding)
                    gross = s*10000*(y/x-1)
                    self.assertAlmostEqual(row["gross"],gross)
                    self.assertAlmostEqual(row["net"],gross-7*(1+y/x)+gross*10/1e8)
                    self.assertAlmostEqual(row["funded"],row["net"]+funding)
                    self.assertAlmostEqual(row["stress_funded"],
                                           gross-15*(1+y/x)+gross*50/1e8+funding)

    def test_prefix_and_invalid_volume(self):
        for s in (1,-1):
            a = path(s,0.,4.)
            a[30,4] = 0
            self.assertEqual(evaluate(a,s,2.,96,SLOT)["protect"]["reason"],"expiry")
            a[1,3] = 100+2*s
            frozen = a.copy()
            ref = evaluate(a,s,2.,96,SLOT)
            np.testing.assert_array_equal(frozen,a)
            self.assertEqual(ref["protect"]["reason"],"protect")
            # T+4:00 and later observations cannot affect the checkpoint.
            a[48:,1:4] = (200.,5.,100+25*s)
            a[48,4] = 0
            a[50:,4] = 0
            self.assertEqual(evaluate(a,s,2.,96,None)["both"],ref["both"])
            a[47,3] = 100-6*s
            a[47,4] = 0
            rows = evaluate(a,s,2.,96,SLOT)
            self.assertTrue(all(row["reason"]=="expiry" for row in rows.values()))

    def test_missing_fills_never_switch_policy(self):
        for j,missing in [(1,{"base","fail","protect","both"}), (2,{"delay"}),
                          (49,{"fail","protect","both"}), (95,{"base","delay"})]:
            a = path(1,-2.,4.)
            a[j,4] = 0
            rows = evaluate(a,1,2.,48,SLOT)
            for name,row in rows.items():
                self.assertEqual(row["status"],"missing" if name in missing else "fill")
                for field in ("entry","exit","gross","net","funding","funded","stress_funded"):
                    self.assertEqual(math.isnan(row[field]),name in missing)
            if j==49:
                self.assertEqual(rows["both"]["reason"],"fail")
                self.assertEqual(rows["both"]["exit_i"],49)

    def test_unavailable_settlement_only_affects_exposed_fills(self):
        for slot in [None, (None,100.,"missing"), (np.nan,100.,"reported"),
                     (.001,np.nan,"mark_close"), (.001,0.,"reported")]:
            r = evaluate(path(-1,-2.),-1,2.,96,slot)
            self.assertEqual(r["base"]["status"],"fill")
            self.assertTrue(math.isfinite(r["base"]["net"]))
            for field in ("funding","funded","stress_funded"):
                self.assertTrue(math.isnan(r["base"][field]))
            self.assertEqual(r["both"]["funding"],0.)
            self.assertEqual(r["both"]["funded"],r["both"]["net"])

    def test_invalid_inputs(self):
        a = path(1)
        for args in [(a[:-1],1,2.,96), (a,0,2.,96), (a,1,2.,50), (a,1,np.nan,48)]:
            with self.assertRaises(ValueError):
                evaluate(*args,SLOT)


if __name__=="__main__":
    unittest.main()
