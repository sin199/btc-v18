"""Synthetic controls only. Run from this directory with python3 -m unittest test_entry."""
import unittest

import numpy as np
import pandas as pd

from entry import confirm

I = 335


def fixture(*rows, expansion=False):
    t = np.arange(I + 20) * 300_000
    b = pd.DataFrame(dict(t=t, o=100., h=101., l=99., c=100., v=1.))
    if expansion:
        b.loc[:I-48, ["o", "h", "l", "c"]] = [97., 98., 96., 97.]
    for j, values in enumerate(rows, I + 1):
        b.loc[j, ["o", "h", "l", "c"]] = values
    return b


def mirror(b):
    out = b.copy()
    for dest, source in zip("ohlc", "olhc"):
        out[dest] = 200 - b[source]
    return out


class EntryTests(unittest.TestCase):
    def check(self, b, regime, steps, reason):
        for s, x in [(1, b), (-1, mirror(b))]:
            expected = (I+steps if reason not in ("timeout", "failed_expansion", "bad_data") else None, reason)
            with self.subTest(side=s, regime=regime, reason=reason):
                for count in range(steps):
                    self.assertEqual(confirm(x.iloc[:I+1+count], I, s, regime), (None, "pending"))
                self.assertEqual(confirm(x.iloc[:I+1+steps], I, s, regime), expected)
                # Later bars, including bad data, cannot revoke or advance confirmation.
                x = x.copy()
                x.loc[I+1+steps:, "c"] = np.nan
                self.assertEqual(confirm(x, I, s, regime), expected)

    def test_two_closes_and_strict_threshold(self):
        b = fixture([100,103,99,102], [102,103,100,101], [101,104,101,103], [103,104,101,102])
        self.check(b, "trend", 4, "breakout")
        b.loc[I-23, "h"] = 103
        self.check(b, "trend", 12, "timeout")

    def test_retest_and_zero_volume_interrupt(self):
        b = fixture([100,101,98,99], [99,101,98,101], expansion=True)
        self.check(b, "trend", 2, "retest")
        self.check(b, "expansion", 2, "retest")
        b.loc[I+1, "v"] = 0
        self.check(b, "trend", 12, "timeout")
        b = fixture(*([[100,103,99,102]] * 5))
        b.loc[I+2, "v"] = 0
        self.check(b, "trend", 4, "breakout")

    def test_expansion_invalidates_on_close_not_wick(self):
        b = fixture([100,104,97,102], [102,104,100,103], expansion=True)
        self.check(b, "expansion", 2, "breakout")
        b.loc[I+1, "c"] = 98
        self.check(b, "expansion", 1, "failed_expansion")

    def test_range_reclaim_precedes_reversal(self):
        self.check(fixture([100,103,98,102]), "range", 1, "reclaim")
        self.check(fixture([100,103,99,102]), "range", 1, "reversal")
        self.check(fixture([101,103,98,100]), "range", 12, "timeout")

    def test_last_decision_and_timeout(self):
        b = fixture()
        b.loc[I+12, ["h", "c"]] = [103.,102.]
        self.check(b, "range", 12, "reversal")
        b = fixture()
        b.loc[I+13, ["h", "c"]] = [103.,102.]
        self.assertEqual(confirm(b, I, 1, "range"), (None, "timeout"))

    def test_clock_and_input_safety(self):
        b = fixture()
        self.assertEqual(confirm(b, 47, 1, "expansion"), (None, "warmup"))
        with self.assertRaises(ValueError):
            confirm(b, I, 0, "trend")
        b.loc[I+2, "t"] += 300_000
        self.check(b, "trend", 2, "bad_data")
        b.loc[I-1, "h"] = np.nan
        self.assertEqual(confirm(b, I, 1, "trend"), (None, "bad_data"))


if __name__ == "__main__":
    unittest.main()
