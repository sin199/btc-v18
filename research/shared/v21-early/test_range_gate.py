"""Synthetic boundary and prefix checks for the fixed range rule."""
import unittest

import numpy as np
import pandas as pd

from range_gate import select


def bars(side=1, room_bp=90):
    # C=100. The first 276 closes offset a one-unit adverse move at minute 45.
    x = np.full(288, 100.)
    x[:276] += side*(room_bp*288/100 + 1)/276
    x[-4] -= side
    o = x.copy()
    o[-12] = 100+side
    o[-3] = x[-4]
    return pd.DataFrame(dict(t=300000*np.arange(288), o=o, h=110., l=90., c=x, v=1.))


def check(x, side=1):
    return select(x, 287, side, "range")


class RangeGate(unittest.TestCase):
    def test_room_threshold_mirrored(self):
        for s in (1, -1):
            self.assertEqual(check(bars(s, 60), s), (True, "pass"))
            self.assertEqual(check(bars(s, 59.99), s), (False, "low_room"))
            self.assertEqual(check(bars(-s), s), (False, "low_room"))
            x = bars(s)
            x.loc[:275, "v"] = 0.01
            self.assertEqual(check(x, s), (False, "low_room"))

    def test_adverse_leg_and_last_quarter(self):
        for s in (1, -1):
            x = bars(s)
            self.assertEqual(check(x, s), (True, "pass"))
            x.loc[276, "o"] = x.loc[284, "c"]
            self.assertEqual(check(x, s), (False, "no_push"))
            x.loc[276, "o"] = 100+1.01*s
            self.assertEqual(check(x, s), (False, "no_recovery"))
            x.loc[276, "o"] = 100+0.99*s
            self.assertEqual(check(x, s), (True, "pass"))
            x.loc[285, "o"] = 100
            self.assertEqual(check(x, s), (False, "no_recovery"))

    def test_missing_or_invalid_inputs(self):
        x = bars()
        self.assertEqual(select(x, 286, 1, "range"), (False, "warmup"))
        for i, key, value in [(0, "t", 1), (2, "l", 0), (7, "v", -1),
                              (50, "h", 91), (287, "c", np.nan)]:
            y = x.copy()
            y.loc[i, key] = value
            self.assertEqual(check(y), (False, "bad_data"))
        x.loc[275, "v"] = 0
        self.assertEqual(check(x), (True, "pass"))
        x.loc[276, "v"] = 0
        self.assertEqual(check(x), (False, "no_volume"))
        for side, regime in [(1, "trend"), (0, "range")]:
            with self.assertRaises(ValueError):
                select(x, 287, side, regime)

    def test_no_extra_history_or_future(self):
        x = bars()
        full = pd.concat([x, x, x], ignore_index=True)
        full["t"] = 300000*np.arange(len(full))
        full.loc[:287, "c"] = np.nan
        full.loc[576:, "v"] = -1
        for end in (576, 577, 624, 864):
            self.assertEqual(select(full.iloc[:end], 575, 1, "range"), (True, "pass"))
        self.assertEqual(select(full, 575, -1, "range"), (False, "low_room"))


if __name__=="__main__":
    unittest.main()
