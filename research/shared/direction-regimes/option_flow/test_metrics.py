"""Test fixed denominators, time sensitivity, same-subset controls and both legs of cost."""
import unittest

import numpy as np
import pandas as pd

from .metrics import both, pair, summary, waves
from .common import A, M


def fixture():
    p = pd.DataFrame({"d": A+np.arange(4)*60*M, "window": ["primary"]*4, "minutes": [2]*4,
                      "Flow": [1, -1, 1, -1], "Agree": [1, 0, 0, -1],
                      "side": [1, -1, 0, 1], "actual": [1, 1, -1, 0],
                      "ready": [1, 0, 0, 0], "pre": [-1, -1, -1, 0], "full_five": [1, 0, 0, 1],
                      "move": [100, 100, -100, 0], "turns": [2.01, 2.01, 1.99, 2.],
                      "expense": [0, 2, 0, 0], "event": [0, 1, 0, 0],
                      "wave_start": [A+8*M, A+75*M, 0, 0], "valid": [1, 1, 0, 0],
                      "side_start": [1, 1, 0, 0], "by": [1, 0, 0, 0]})
    for t in (1, 5, 15):
        p[f"mark_{t}"], p[f"dir_{t}"] = 100, 0
    return p


class AccountingTest(unittest.TestCase):
    def test_no_touch_and_unknown_are_not_correct(self):
        p = fixture()
        r = summary(p, "Flow")
        self.assertEqual((r["first_right"], r["resolved"], r["first_rate"], r["first_per_sent"]),
                         (2, 3, 2/3, 0.5))
        self.assertEqual((r["end_right"], r["flat"], r["before"], r["too_fast"], r["strict"]),
                         (1, 1, 1, 1, 1))
        self.assertEqual(r["funding_cross"], 1)
        self.assertAlmostEqual(r["net7_bp"], (-100+2-7*8.01)/4)
        self.assertAlmostEqual(r["net15_bp"], (-100+2-15*8.01)/4)
        self.assertAlmostEqual(summary(p, "Flow", -1)["funding_paid_bp"], -1)
        self.assertEqual(summary(p, "Agree")["sent"], 2)
        self.assertEqual(summary(p.assign(Flow=0), "Flow")["first_rate"], "")
        res = pair(p.Flow.to_numpy(), np.array([0, -1, 0, 1]), p.side.to_numpy())
        self.assertEqual((res["n"], res["corrected"], res["broken"], res["change"]), (3, 1, 1, 0))

    def test_both_and_wave_misses(self):
        a = fixture()
        b = a.assign(side=[-1, -1, 0, 1])
        res = both(a, b, "Flow")
        self.assertEqual((res["both_correct"], res["common"], res["opposite"], res["neither_touched"]),
                         (1, 3, 1, 1))
        e = pd.DataFrame(dict(touch=[A+8*M, A+75*M, A+180*M], side=[1, 1, -1]))
        hits = waves(a, e, "Flow", 0)
        self.assertEqual((hits["right"], hits["opposite"], hits["silent"], hits["missed"]), (1, 1, 1, 2))
        self.assertEqual(waves(a, e, "Agree", 0)["silent"], 2)
        self.assertEqual(waves(a, e, "Flow", -1)["missed"], 1)
