"""Synthetic checks for direction eligibility. No historical returns are used."""
import unittest

import numpy as np
import pandas as pd

from direction import decide


def tape(prices):
    prices = np.asarray(prices, dtype=float)
    return pd.DataFrame(dict(t=np.arange(len(prices))*300000, o=prices, h=prices+50,
                             l=prices-50, c=prices, v=1.0))


def state(name, bias=0, ends=(335,)):
    return pd.DataFrame(dict(regime=name, bias=bias), index=pd.Index(ends, name="i"))


class Direction(unittest.TestCase):
    def test_range_both_signs_and_reference_boundary(self):
        for sign in (-1, 1):
            for gap, reason in [(0, "no_side"), (27, "low_room"), (28, "pass"),
                                (50, "pass"), (51, "outside_range")]:
                bars = tape([10000 + gap*sign]*288 + [10000]*48)
                row = decide(bars, state("range")).iloc[0]
                self.assertEqual(row.raw_side, sign if gap else 0)
                self.assertEqual(row.gate_reason, reason)
                self.assertEqual(row.side, sign if reason == "pass" else 0)
                self.assertAlmostEqual(row.dir_room_bp, gap)

    def test_weighted_reference_and_current_hour(self):
        bars = tape([9980]*144 + [10060]*144 + [10600]*36 + [10000]*12)
        bars.loc[:143, "v"] = 3
        row = decide(bars, state("range")).iloc[0]
        self.assertEqual(row.dir_anchor, 10000)
        self.assertEqual(row.dir_hour, 10000)
        self.assertEqual(row.raw_side, 0)
        bars.loc[324:334, "v"] = 0
        row = decide(bars, state("trend", 1)).iloc[0]
        self.assertEqual(row.gate_reason, "against_hour")

    def test_following_requires_room_and_confirmation(self):
        for regime in ("trend", "expansion"):
            for sign in (-1, 1):
                for change, reason in [(0, "against_hour"), (-10, "against_hour"), (10, "pass")]:
                    bars = tape([10000]*335 + [10000+sign*change])
                    row = decide(bars, state(regime, sign)).iloc[0]
                    self.assertEqual(row.raw_side, sign)
                    self.assertEqual(row.side, sign if reason == "pass" else 0)
                    self.assertEqual(row.gate_reason, reason)
                    self.assertAlmostEqual(row.dir_room_bp, 100)
                    # A single large bar in the preceding day cannot raise the median.
                    bars.loc[48:287, ["h", "l"]] = [10010, 9990]
                    row = decide(bars, state(regime, sign)).iloc[0]
                    self.assertEqual(row.gate_reason, "low_room")

    def test_missing_data(self):
        for rows, field, bad in [(slice(0, 287), "v", 0), (335, "v", 0), (89, "l", -1),
                                 (334, "v", np.nan), (63, "h", np.inf), (230, "v", -1)]:
            bars = tape([10000]*335 + [9990])
            bars.loc[rows, field] = bad
            row = decide(bars, state("expansion", -1)).iloc[0]
            self.assertEqual((row.gate_reason, row.side, row.raw_side), ("bad_data", 0, 0))

    def test_truncation_and_alignment(self):
        rng = np.random.default_rng(2103)
        bars = tape(10000+rng.normal(size=48*40+17).cumsum()*8)
        bars["v"] = rng.uniform(0.1, 9, size=len(bars))
        states = state(["warmup","range","trend","expansion"]*10, [0,0,1,-1]*10,
                       np.arange(47, len(bars), 48))
        whole = decide(bars, states)
        self.assertTrue((whole.iloc[:6].gate_reason=="warmup").all())
        self.assertTrue((whole.loc[states.regime=="warmup", "side"]==0).all())
        self.assertTrue(((whole.side==whole.raw_side) | (whole.side==0)).all())
        for i in states.index:
            prefix = decide(bars.iloc[:i+1], states.loc[:i])
            pd.testing.assert_frame_equal(prefix, whole.loc[:i], check_exact=True)
        sliced = decide(bars, states.iloc[::2])
        pd.testing.assert_frame_equal(sliced, whole.iloc[::2], check_exact=True)
        with self.assertRaises(ValueError):
            decide(bars, state("range", ends=[330]))


if __name__=="__main__":
    unittest.main()
