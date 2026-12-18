"""Deterministic synthetic tests for V21 full-position exits."""
import unittest

import pandas as pd

from runner import simulate

I, START, END = 47, 49, 95


def path():
    return pd.DataFrame(dict(t=range(0, 100*300000, 300000), o=1000., h=1000.2,
                             l=999.8, c=1000., v=1.))


def put(bars, j, side, opened, upper, lower, close):
    """Specify candle displacements in units of favorable movement from 1,000."""
    high, low = sorted([1000+side*upper, 1000+side*lower], reverse=True)
    bars.loc[j, ["o","h","l","c"]] = (1000+side*opened, high, low, 1000+side*close)


def run(bars, side=1, tick=.1, start=START):
    return simulate(bars, I, start, side, "trend", tick)


class TestRunner(unittest.TestCase):
    def test_wicks_one_r_and_favorable_open_do_not_activate(self):
        for side in (-1, 1):
            b = path()
            put(b, START, side, 0, 12, -1, 3)
            put(b, START+1, side, 8, 15, 1, 5.9)
            r = run(b,side)
            self.assertEqual(r["distance"],3.)
            self.assertEqual(r["initial"],1000.-side*3)
            self.assertEqual(r["target"],1000.+side*6)
            self.assertFalse(r["moves"])
            self.assertEqual(r["legs"],[dict(j=END,price=1000.,weight=1.,
                                              reason="expiry",at="close")])

    def test_exact_activation_monotone_tracking_and_next_bar_effect(self):
        for side in (-1, 1):
            b = path()
            # The activation candle traded below the future line, but above the old one.
            cases = [(0,12,-2,6), (6,7,4,5), (5,11,4,9), (9,10,6,7)]
            for k,values in enumerate(cases):
                put(b, START+k, side, *values)
            r = run(b,side)
            self.assertEqual(r["moves"],[dict(j=START+1,stop=1000.+side*3),
                                         dict(j=START+3,stop=1000.+side*6)])
            self.assertEqual(r["legs"],[dict(j=START+3,price=1000.+side*6,
                                              weight=1.,reason="trail",at="intrabar")])
            self.assertFalse(r["ambiguous"])
            b.loc[START+4:,["h","l"]] = [4000.,1.]
            self.assertEqual(run(b,side),r)

    def test_old_stop_precedes_activation_and_gap(self):
        for side in (-1,1):
            b = path()
            put(b, START, side, 0, 11, -3, 10)
            r = run(b,side)
            self.assertFalse(r["moves"])
            self.assertFalse(r["ambiguous"])
            self.assertEqual(r["legs"],[dict(j=START,price=1000.-side*3,
                                              weight=1.,reason="initial",at="intrabar")])
            put(b, START, side, 0, 11, -2, 10)
            # A gap through the new stop gets the worse actual open.
            r = run(b,side)
            self.assertEqual(r["legs"],[dict(j=START+1,price=1000.,weight=1.,
                                              reason="trail",at="open")])

    def test_risk_window_tick_rounding_and_truncation(self):
        b = path()
        b.loc[I-13:I,["h","l"]] = [1001.03,998.97]
        b.loc[I+1:I+14,["h","l"]] = [2000.,1.]
        b.loc[I+15,"o"] = 1000.02
        r = run(b,tick=.01,start=I+15)
        self.assertEqual((r["distance"],r["initial"],r["target"]),(4.12,995.90,1008.26))
        self.assertEqual(run(b.iloc[:END+1],tick=.01,start=I+15),r)
        with self.assertRaisesRegex(ValueError,"invalid window"):
            run(b.iloc[:END],tick=.01,start=I+15)
        for bad in (I+1,I+16):
            with self.assertRaisesRegex(ValueError,"invalid window"):
                run(b,start=bad)

    def test_no_volume_and_expiry_priority(self):
        b = path()
        put(b, START+1, 1, 0, 12, -4, 9)
        b.loc[START+1,"v"] = 0.
        put(b, END, 1, 0, 12, -1, 8)
        r = run(b)
        self.assertFalse(r["moves"])
        self.assertEqual(r["legs"],[dict(j=END,price=1008.,weight=1.,
                                          reason="expiry",at="close")])
        b.loc[END,"l"] = 996.
        self.assertEqual(run(b)["legs"][0]["reason"],"initial")
        b.loc[END,"v"] = 0.
        with self.assertRaisesRegex(ValueError,"untradable_expiry"):
            run(b)
        b.loc[START,"v"] = 0.
        with self.assertRaisesRegex(ValueError,"untradable_entry"):
            run(b)

    def test_fee_floor_on_large_entry_gap(self):
        for side in (-1,1):
            b = path()
            b.loc[START:,["o","h","l","c"]] += 2000.
            b.loc[START,["c","h" if side==1 else "l"]] = 3000.+side*6
            r = run(b,side)
            self.assertEqual(r["moves"],[dict(j=START+1,stop=r["be"])])
            self.assertEqual(r["legs"][0]["reason"],"breakeven")
            def net(y):
                x = 3000*(1+side*.0002)
                z = y*(1-side*.0002)
                return side*(z-x)-.0005*(z+x)
            self.assertGreaterEqual(net(r["be"]),0)
            self.assertLess(net(r["be"]-.1*side),0)


if __name__=="__main__":
    unittest.main()
