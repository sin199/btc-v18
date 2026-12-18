"""Small deterministic cases independent of the historical calibration."""
from types import SimpleNamespace
import unittest

import numpy as np
import pandas as pd

from replay7 import RULES, parameters, settle
from score7 import attribution, summary, tail


class Checks(unittest.TestCase):
    def test_structural_stop(self):
        f = SimpleNamespace(atr=2., low4=95., high4=107.)
        for s, width, invalid in ((1,5.5,94.5), (-1,7.5,107.5)):
            table = list(parameters(100., s, f))
            self.assertEqual(tuple(r[0] for r in table), RULES)
            self.assertEqual(table[4], ("struct","stop",width,False))
            self.assertEqual(list(parameters(invalid, s, f))[4], ("struct","stop",4.,True))

    def test_costs_at_same_price(self):
        for s in (1,-1):
            slot = (.001, 100., "perp_close")
            full = settle(100., s, [(6,1.,100.,"expiry")], slot)
            half = settle(100., s, [(5,.5,100.,"half"),(6,.5,100.,"expiry")], slot)
            stopped = settle(100., s, [(5,.5,100.,"half"),(6,.5,100.,"stop")], slot)
            for result, weight in ((full,1.), (half,.5), (stopped,0.)):
                self.assertAlmostEqual(result["net"], -14.)
                self.assertAlmostEqual(result["funded"], -14.-s*weight*10)
                self.assertAlmostEqual(result["stress_funded"], -30.-s*weight*10)
            self.assertEqual(half["funded"], half["adverse_funded"])
            self.assertAlmostEqual(stopped["adverse_funded"], -14.-5*(1-s*.0002)*(1-s*.0005))

    def test_attribution(self):
        def row(y):
            return pd.DataFrame(dict(funded=y, entry=100, gross=y, net=y, funding=0.))
        a = row([-30.,20.,-20.,60.])
        b = row([-100.,-10.,10.,110.])
        pair = attribution(a, b)
        self.assertEqual(pair["winners_bp"], -20)
        self.assertEqual(pair["losers_bp"], 25)
        self.assertEqual(pair["delta_bp"], 5)
        self.assertEqual(pair["tail_delta_bp"], 70)
        self.assertEqual(pair["loss_to_win"], 1)
        self.assertEqual(pair["win_to_loss"], 1)
        self.assertEqual(tail(np.arange(21)), .5)
        s = summary(b.assign(stress_funded=b.net, adverse_funded=b.net, dist=2.,
                             fallback=False, last_reason="expiry", first_qty=1.))
        self.assertEqual(s["drawdown_bp"], 110.)
        self.assertEqual(s["large_loss"], 1)


if __name__ == "__main__":
    unittest.main()
