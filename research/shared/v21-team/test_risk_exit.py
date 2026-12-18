"""Synthetic paths only, no market outcomes used."""
import unittest

import pandas as pd

from risk_exit import simulate

I, START, END = 47, 49, 95


def path():
    return pd.DataFrame(dict(t=range(0, 100*300000, 300000), o=1000., h=1000.2,
                             l=999.8, c=1000., v=1.))


def run(bars, side=1, tick=.1, start=START):
    return simulate(bars, I, start, side, "trend", tick)


class TestExit(unittest.TestCase):
    def test_risk_is_frozen_at_signal(self):
        b = path()
        b.loc[I-13:I, ["h","l"]] = [1001.03, 998.97]
        b.loc[I+1:START+1, ["h","l"]] = [1111., 777.]
        b.loc[START+2, "o"] = 1001.
        r = run(b, tick=.01, start=START+2)
        self.assertEqual(r["distance"], 4.12)
        self.assertEqual((r["initial"], r["target"]), (996.88, 1005.12))
        self.assertEqual(r["legs"], [dict(j=END, price=1000., weight=1.,
                                          reason="expiry", at="close")])
        b.loc[END+1:, "l"] = 0.
        self.assertEqual(run(b, tick=.01, start=START+2),r)

    def test_unknown_intrabar_order_takes_loss(self):
        for side in (-1, 1):
            b = path()
            b.loc[START, ["h","l"]] = [1003.,997.]
            r = run(b,side)
            self.assertTrue(r["ambiguous"])
            self.assertEqual(r["legs"], [dict(j=START, price=1000.-side*3.,
                weight=1., reason="initial", at="intrabar")])
            self.assertFalse(r["moves"])

    def test_opening_gap_precedes_extrema(self):
        for side in (-1, 1):
            b = path()
            b.loc[START+1, ["o","h","l"]] = [1000.-side*5,1006.,994.]
            r = run(b,side)
            self.assertEqual(r["legs"][0]["price"],1000.-side*5)
            self.assertEqual(r["legs"][0]["at"],"open")
            b.loc[START+1,"o"] = 1000.+side*5
            r = run(b,side)
            self.assertFalse(r["ambiguous"])
            self.assertEqual(r["legs"],[
                dict(j=START+1,weight=.5,reason="target",price=1000.+side*3,at="open"),
                dict(j=START+1,weight=.5,reason="initial",price=1000.-side*3,at="intrabar")])
            self.assertFalse(r["moves"])

    def test_fee_floor_and_activation_delay(self):
        for side in (-1, 1):
            b = path()
            b.loc[START, "h" if side==1 else "l"] = 1000.+side*15.
            r = run(b,side)
            # Large wick with a flat close only moves to break-even next bar.
            self.assertEqual(r["moves"], [dict(j=START+1,stop=r["be"])])
            self.assertEqual(r["legs"][1],dict(j=START+1,price=1000.,weight=.5,
                reason="breakeven",at="open"))
            def after_cost(y):
                x = 1000*(1+side*.0002)
                z = y*(1-side*.0002)
                return side*(z-x)-.0005*(z+x)
            self.assertGreaterEqual(after_cost(r["be"]),0)
            self.assertLess(after_cost(r["be"]-.1*side),0)

    def test_trailing_is_monotone_and_uses_closes(self):
        for side in (-1, 1):
            b = path()
            for k,(op,hi,lo,cl) in enumerate([(0,9,-1,5),(5,8,3,4),(4,10,3,7),(7,9,4,5)]):
                h,l = sorted([1000.+side*hi,1000.+side*lo],reverse=True)
                b.loc[START+k,["o","h","l","c"]] = [1000.+side*op,h,l,1000.+side*cl]
            r = run(b,side)
            self.assertEqual(r["moves"],[dict(j=START+1,stop=1000.+2*side),
                                         dict(j=START+3,stop=1000.+4*side)])
            self.assertEqual(r["legs"][1],dict(j=START+3,price=1000.+side*4,weight=.5,
                reason="trail",at="intrabar"))

    def test_expiry_and_zero_volume(self):
        b = path()
        b.loc[START+3,["h","l","v"]] = [1050.,950.,0.]
        b.loc[END,"h"] = 1004.
        r = run(b)
        self.assertEqual(r["legs"], [
            dict(j=END,price=1003.,weight=.5,reason="target",at="intrabar"),
            dict(j=END,price=1000.,weight=.5,reason="expiry",at="close")])
        self.assertFalse(r["moves"])
        b.loc[END,"v"] = 0
        with self.assertRaisesRegex(ValueError,"untradable_expiry"):
            run(b)
        b.loc[START,"v"] = 0
        with self.assertRaisesRegex(ValueError,"untradable_entry"):
            run(b)


if __name__=="__main__":
    unittest.main()
