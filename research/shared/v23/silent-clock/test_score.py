import unittest

import numpy as np
import pandas as pd

from data import M, CUT
from events import observe
from score import flags_for, pnl, wave_tables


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

    def test_silence_sources_and_switch(self):
        q = pd.DataFrame(dict(t=M*np.array([0, 40, 100, 150, 200]), K=[1, 0, 1, 0, 1],
                              A=[0, 0, 1, 0, 0], old=[0, 1, 1, 1, 0], new=[0, 1, 1, 1, 0]))
        w = pd.DataFrame(dict(touch=M*np.array([15, 55, 107, 131, 165, 250]), side=1,
                              anchor=M*np.array([0, 42, 102, 100, 160, 240])))
        a = pd.DataFrame(dict(t=[100*M], side=1))
        f = flags_for(q, w, a, "A", 2)
        self.assertEqual(list(f.reason), ["score","hidden","none","none","cooldown","structure"])
        self.assertEqual(list(f.status[2:4]), ["early", "late"])
        c = pd.DataFrame(dict(t=M*np.array([40, 100]), side=[1, -1]))
        g = flags_for(q, w, c, "C", 2)
        self.assertEqual(g.status[1], "early")
        self.assertEqual(g.status[2], "wrong")
        result = wave_tables(pd.concat([f, g, g.assign(model="E")], ignore_index=True))
        change = result["transitions"][0]
        self.assertEqual((change["gained"], change["lost"], change["net"]), (1, 1, 0))

    def test_carry_from_warmup(self):
        q = pd.DataFrame(dict(t=[1*M], K=[0], A=[0], old=[1], new=[1]))
        w = pd.DataFrame(dict(touch=[10*M], side=1, anchor=0))
        selected = pd.DataFrame(dict(t=[], side=[]))
        self.assertEqual(flags_for(q, w, selected, "A", 2).reason[0], "hidden")
