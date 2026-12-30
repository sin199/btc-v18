import unittest
import numpy as np
import pandas as pd
from .grade import gate, score, summarize


class TestGrade(unittest.TestCase):
    def test_fixed_clock(self):
        a = pd.DataFrame(dict(clock="Q", window="primary", month="2024-01", d=np.arange(5),
              minutes=2, block=10, move=[80., 0., -50., 3., np.nan],
              event=[500, 0, 700, 0, 0], fee=[2., 0., 3., 0., np.nan],
              turns=[2.008, 2., 1.995, 2.0003, np.nan], actual=[1, 0, -1, 1, 0],
              touch_side=[1, 0, 1, 1, 0], state=["single", "both", "single", "single", "unknown"],
              eligible=[1, 0, 0, 1, 0], sustained=[1, 0, 0, 1, 0], fresh=[1, 1, 0, 1, 1],
              first=[5, 0, 10, 20, -1], side_start=[1, 0, -1, 1, 0], received=1, anchor_start=3,
              First=[1, -1, -1, 0, 1]))
        b = score(a, "First")
        row = summarize(b, ["rule"]).iloc[0]
        self.assertEqual([row[k] for k in ("n", "issued", "priced", "flat", "missing", "end_ok")],
                         [5, 4, 3, 1, 1, 2])
        self.assertEqual((row.resolved, row.first_ok, row.strict, row.wave), (3, 1, 1, 2))
        self.assertAlmostEqual(b.net7.iat[2], 50+3-7*1.995)
        self.assertAlmostEqual(b.net15.iat[0], 80-2-15*2.008)
        self.assertAlmostEqual(row.first_accuracy, 1/3)
        self.assertAlmostEqual(row.first_low, 1/5)
        self.assertAlmostEqual(row.first_high, 3/5)
        self.assertTrue(b.net7.iloc[3:].isna().all())

    def test_no_denom_or_no_increment_fails(self):
        rows = [dict(clock="Q", rule="First", window="primary", minutes=t, side=s, issued=n, n=n,
                     end_ok=n*7//10, resolved=n, first_ok=n*7//10)
                for t in (2, 5) for s, n in (("all", 600), ("long", 300), ("short", 300))]
        a = pd.DataFrame(rows)
        b = pd.DataFrame([dict(compare="best", minutes=t, metric=m, empty=0, low=.01)
                          for t in (2, 5) for m in ("end", "first")])
        self.assertTrue(gate(a, b)["passed"])
        a.loc[2, "resolved"] = 0
        b.loc[0, "low"] = -.001
        self.assertEqual(set(gate(a, b)["failed"]), {"first_2_short", "beat_end_2"})


if __name__ == "__main__":
    unittest.main()
