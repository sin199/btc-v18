import unittest

import numpy as np
import pandas as pd

from data import M, CUT
from events import observe
from score import flags_for, pnl, wave_tables, crossed, changes


class Delivery(unittest.TestCase):
    def test_first_bar_and_dual_touch(self):
        q = pd.DataFrame(dict(t=[CUT[0]], H=10100, L=9900))
        tape = np.full((42, 7), 10000)
        tape[1+2+5, 1] = 10020
        px, ms, bad = np.full(41, 10000), np.zeros(41, dtype=int), np.zeros(41, dtype=bool)
        px[32] = 10005
        ms[2] = 20

        def test():
            return observe(q, 2, tape, (px, ms, bad)).iloc[0]
        self.assertEqual(test().usable_side, 0)
        ms[7] = 20
        self.assertEqual(test().usable_side, 1)
        tape[8, 2] = 9980
        self.assertEqual(test().touch, 0)
        px[32] = 0
        self.assertEqual(test().actual, 0)

    def test_funding_bounds(self):
        u = pd.DataFrame(dict(t=[0, 0, 0], lag=2, entry=[10000, 10000, 0], exit=10030,
                              side=[1, -1, 1], entry_ms=50, exit_ms=500))
        pnl(u, np.array([2*M+50, 32*M+500, 32*M+501]), np.array([6., 2., 4.]))
        self.assertEqual(u.events.tolist(), [1, 1, 0])
        self.assertEqual(u.net14[:2].tolist(), [14., -42.])
        self.assertTrue(np.isnan(u.net30.iloc[2]))

    def test_signal_at_deadline(self):
        w = pd.DataFrame(dict(touch=M*np.array([10, 70, 130, 190]), side=[1, 1, 1, -1],
                              anchor=M*np.array([5, 65, 124, 185])))
        u = pd.DataFrame(dict(t=M*np.array([0, 60, 120, 180]), side=1, entry=1,
                              entry_ms=[0, 1, 0, 0], joint=1))
        flags = pd.concat([flags_for(w, u, "J", d) for d in (2, 5)])
        waves, dual = wave_tables(flags)
        self.assertEqual(waves[1], dict(model="J", lag=5, side=0, waves=4, caught=3,
                                        late=1, wrong=1, silent=0))
        self.assertEqual(dual[0], dict(model="J", side=0, waves=4, nominal=2, priced=1, joint=1))

    def test_early_twice_requires_same_alert(self):
        w = pd.DataFrame(dict(touch=[30*M], side=[1], anchor=[10*M]))
        u = pd.DataFrame(dict(t=[0], side=1, entry=1, entry_ms=0, joint=1))
        fast, slow = [flags_for(w, u, "J", d) for d in (2, 5)]
        slow.loc[0, "t"] = M
        self.assertEqual(wave_tables(pd.concat([fast, slow]))[1][0]["nominal"], 0)

    def test_missing_entry(self):
        w = pd.DataFrame(dict(touch=[30*M], side=[1], anchor=[10*M]))
        u = pd.DataFrame(dict(t=[0], side=1, entry=0, entry_ms=-1, joint=0))
        flags = pd.concat([flags_for(w, u, "J", d) for d in (2, 5)])
        result = wave_tables(flags)[1][0]
        self.assertEqual((result["nominal"], result["priced"]), (1, 0))

    def test_disjoint_clocks(self):
        q = pd.DataFrame(dict(t=[1, 2], e=[1, -1], A=[1, 0], J=[1, 0], I=[0, 1],
                              a=[1, 0], j=[-1, 1], b=[0, -1], x=[0, 1], u=[0, -1]))
        z = crossed(q).set_index("model")
        self.assertEqual(set(z[z.t == 1].index), {"A", "J"})
        self.assertEqual(set(z[z.t == 2].index), set("IBXUFG"))
        self.assertEqual(z.loc["F", "side"], 1)
        self.assertEqual(z.loc["X", "side"], 1)

    def test_late_is_not_a_gain(self):
        f = pd.DataFrame(dict(touch=[1, 2, 3, 1, 2, 3], lag=5, side=[1, 1, -1]*2,
                              model=list("XXXJJJ"),
                              status=["early", "late", "early", "early", "early", "wrong"]))
        self.assertEqual(list(changes(f))[3], dict(lag=5, side=0, retained=1,
                                                   gained=1, lost=1, net=0))
