from itertools import combinations
import unittest

import numpy as np
import pandas as pd

from data import CUT, EPOCH, M
from lead import match, maximum, rebuild


class Lead(unittest.TestCase):
    def test_exhaustive_bound(self):
        rng = np.random.default_rng(109)
        for _ in range(50):
            t = M*np.sort(rng.choice(300, 9, replace=False))
            brute = max(k for k in range(1, 10)
                        if any(all(b-a >= 60*M for a, b in zip(choice, choice[1:]))
                               for choice in combinations(t, k)))
            self.assertEqual(maximum(t), brute)

    def test_reference(self):
        tape = np.full((31, 7), 10000)
        tape[5, 1] = 10020
        tape[30, 0] = 10021
        w = rebuild(tape, EPOCH, EPOCH+31*M)
        self.assertEqual(list(w.touch), [EPOCH+5*M])
        tape[5, 2] = 9980
        self.assertTrue(rebuild(tape, EPOCH, EPOCH+31*M).empty)

    def test_anchor_one_millisecond(self):
        # Use a compact clock by replacing the two historical offsets for this test only.
        from unittest.mock import patch
        t = CUT[4]
        q = pd.DataFrame(dict(t=[t], a=1, H=10100, L=9900))
        w = pd.DataFrame(dict(touch=[t+12*M], anchor=[t+5*M], side=1))
        tape = np.full((42, 7), 10000)
        data = (np.full(41, 10000), np.zeros(41, dtype=int), np.zeros(41, dtype=bool))
        local = CUT.copy()
        local[0] = t
        with patch("lead.CUT", local), patch("lead.EPOCH", t-M), patch("events.CUT", local):
            r = match(q, w, tape, data)
            self.assertTrue(r["first"].iloc[0])
            self.assertFalse(r["second"].iloc[0])
            # Two candidates may map to one wave. Preserve candidate row order.
            repeated = pd.concat([q, q.assign(t=t+5*M)], ignore_index=True)
            later = w.assign(anchor=t+10*M, touch=t+19*M)
            pair = match(repeated, later, tape, data)
            self.assertEqual(pair.wave.tolist(), [0, 0])
            data[1][5] = 1
            self.assertFalse(match(q, w, tape, data)["first"].iloc[0])
