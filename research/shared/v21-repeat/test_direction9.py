"""Synthetic checks of both clocks, cutoff times and episode accounting."""
import unittest

import numpy as np
import pandas as pd

from direction9 import build, HOUR, SLOT


STEP = 300_000
START = 102*SLOT
END = START+6*SLOT


def venue(sign):
    c = np.repeat(1000.+sign*np.arange(216),48)
    bars = pd.DataFrame(dict(t=np.arange(len(c))*STEP, o=c, h=c+.25, l=c-.25, c=c, v=1.))
    rates = {k*SLOT:(-sign*k*1e-6,1.,"reported") for k in range(108)}
    return bars, rates


class DirectionTests(unittest.TestCase):
    def test_clocks_and_prior(self):
        for sign in (-1,1):
            data = {v:venue(sign) for v in ("bn","by")}
            for shift in (0,4):
                x = build(data,START,END,shift)
                n = 6 if shift==0 else 5
                start = START+shift*HOUR
                np.testing.assert_array_equal(x.t,start+np.arange(n)*SLOT)
                self.assertEqual(x.window.tolist(),(["midnight","open","open"]*2)[:n])
                self.assertTrue((x.side==sign).all() and x.chosen.all())
                self.assertTrue((x.episode==start).all() and (x.phase=="break").all())
                self.assertEqual(x.age.tolist(),list(range(1,n+1)))
                self.assertEqual(x.prior.tolist(),[0,0,1,1,2,3][:n])
                np.testing.assert_allclose(x.vol,x.bn_atr/x.bn_close)
                np.testing.assert_allclose(x.adx,100.)

    def test_strict_two_venue_phase(self):
        for sign in (-1,1):
            data = {v:venue(sign) for v in ("bn","by")}
            bars = data["by"][0]
            i = START//STEP-1
            bars.loc[i-48,"h" if sign==1 else "l"] = bars.c.iat[i]
            self.assertEqual(build(data,START,END,0).phase.iat[0],"follow")
            bars.loc[i,["c","l" if sign==1 else "h"]] = bars.c.iat[i-48]
            self.assertEqual(build(data,START,END,0).phase.iat[0],"pullback")

    def test_neutral_splits_episode(self):
        data = {v:venue(1) for v in ("bn","by")}
        bars = data["by"][0]
        i = (START+SLOT)//STEP-1
        bars.loc[i,["c","l"]] = bars.c.iat[i]-11
        x = build(data,START,END,0)
        self.assertEqual(x.side.tolist(),[1,0,1,1,1,1])
        self.assertEqual(x.phase.iat[1],"neutral")
        self.assertEqual(x.episode.tolist(),[START,-1]+[START+2*SLOT]*4)
        self.assertEqual(x.age.tolist(),[1,0,1,2,3,4])
        self.assertEqual(x.prior.tolist(),[0,0,0,0,1,2])

    def test_settlement_cutoff(self):
        data = {v:venue(1) for v in ("bn","by")}
        rates = data["by"][1]
        for k in rates:
            rates[k] = (0.,1.,"reported")
        rates[START-3*SLOT] = (-1e-4,1.,"reported")
        rates[START] = (1e-4,1.,"reported")
        orig = build(data,START,END,0)
        shifted = build(data,START,END,4)
        self.assertEqual(orig.by_tilt.tolist(),[1,-1,-1,-1,0,0])
        self.assertEqual(shifted.by_tilt.tolist(),[-1,-1,-1,0,0])
        self.assertTrue(orig.chosen.iat[0])
        self.assertFalse(shifted.chosen.any())
        self.assertEqual(orig.prior.tolist(),[0,0,0,1,0,0])
        del rates[START-93*SLOT]
        with self.assertRaises(ValueError):
            build(data,START,END,0)
        pd.testing.assert_frame_equal(shifted,build(data,START,END,4))

    def test_prefix_includes_only_closed_bars_and_past_settlements(self):
        data = {v:venue(-1) for v in ("bn","by")}
        for shift in (0,4):
            x = build(data,START,END,shift)
            cutoff = x.t.iat[2]
            prefix = {v:(b[b.t<cutoff],{k:r for k,r in s.items() if k<cutoff})
                      for v,(b,s) in data.items()}
            y = build(prefix,START,cutoff+SLOT,shift)
            pd.testing.assert_frame_equal(y,x.iloc[:3],check_exact=True)

    def test_invalid_or_short_window(self):
        with self.assertRaises(ValueError):
            build({},START,END,1)
        self.assertTrue(build({},START,START+SLOT,4).empty)


if __name__=="__main__":
    unittest.main()
