import unittest
import numpy as np
import pandas as pd
from data import CUT, M, DAY
from events import cooldown, edges, features, observe
from predict import labels, decisions


class Clock(unittest.TestCase):
    def test_closed_bars(self):
        tape = np.tile([10000,10001,9999,10000,10,5,0], (70,1))
        tape[0, 1:3] = [10003, 9983]  # gap=3, width=20
        i = np.array([65])
        self.assertEqual(edges(tape, tape, i)[1][0], 1)
        before = features(tape, i)
        tape[65:] = 0
        np.testing.assert_equal(features(tape, i), before)
        self.assertEqual(edges(tape, tape, i)[1][0], 1)
        tape[64,1] = 10003
        self.assertEqual(edges(tape, tape, i)[1][0], 0)
        tape[64,1] -= 1
        tape[0,4] = 0
        self.assertEqual(edges(tape, tape, i)[1][0], 0)

    def test_spacing_and_tie(self):
        np.testing.assert_equal(cooldown(np.array([10,65,70]), np.array([-1,1,1])), [0,2])
        np.testing.assert_equal(decisions(np.array([[1.,1.],[0.,1.]]), np.array([-1,-1])), [1,-1])
        with self.assertRaisesRegex(ValueError, "embargo"):
            labels(pd.DataFrame({"t":[CUT[4]-7*DAY]}), None, None, CUT[4])

    def setUp(self):
        self.q = pd.DataFrame({"t":[CUT[0]+M],"H":[10010],"L":[9990]})
        self.bars = np.tile([10000,10002,9998,10000,10,5,0], (40,1))
        self.bars[8,1] = 10020
        self.p = np.full(40,10000)
        self.p[33] = 10010
        self.ms = np.full(40,500)
        self.bad = np.zeros(40, bool)

    def value(self):
        return observe(self.q, 2, np.vstack([self.bars[0], self.bars]), (self.p, self.ms, self.bad)).iloc[0]

    def test_first_reference_never_wraps(self):
        self.q["t"] = CUT[0]
        self.bars[-1, 3] = 9000
        self.assertEqual(self.value().fresh, 1)
        with self.assertRaisesRegex(ValueError, "prior bar"):
            observe(self.q, 2, self.bars, (self.p, self.ms, self.bad))

    def test_boundary(self):
        self.assertEqual(self.value().usable_side, 1)
        self.ms[8] = 499
        self.assertEqual(self.value().strict_side, 0)
        self.ms[8] = 500
        self.bars[8,2] = 9980
        self.assertEqual(self.value().strict_side, 0)

    def test_no_receipt_minute_leak(self):
        self.bars[3,1] = 10050
        self.assertEqual(self.value().ready, 1)
        self.assertEqual(self.value().strict_side, 0)
        self.p[3] = 10010
        self.assertEqual(self.value().inside, 0)
        self.assertEqual(self.value().fresh, 1)
        self.p[3] = 10020
        self.assertEqual(self.value().fresh, 0)

    def test_missing_and_late(self):
        self.bars[2,2] = 9990
        self.assertEqual(self.value().strict_side, 1)
        self.assertEqual(self.value().usable_side, 0)
        self.p[33] = 0
        self.assertEqual(self.value().actual, 0)
        self.assertEqual(self.value().strict_side, 0)
        self.p[33] = 10030
        self.bad[27] = True
        self.assertEqual(self.value()["first"], -2)


if __name__ == "__main__":
    unittest.main()
