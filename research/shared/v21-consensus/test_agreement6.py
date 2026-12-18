"""Synthetic checks of all paired states and strictly aligned decision clocks."""
from itertools import product
import unittest

import numpy as np
import pandas as pd

from agreement6 import SLOT, combine


def pair():
    rows = list(product((-1, 0, 1), repeat=4))
    def venue(k):
        trend = [r[k] for r in rows]
        tilt = [r[k+1] for r in rows]
        return pd.DataFrame(dict(t=np.arange(len(rows))*SLOT, trend=trend, tilt=tilt,
                                 side=[s if s==u else 0 for s,u in zip(trend, tilt)],
                                 recent_bp=1.5+k, normal_bp=2., close=98000+k, adx14=30.))
    return venue(0), venue(2)


class Agreement(unittest.TestCase):
    def test_all_pairs(self):
        bn, by = pair()
        by.index += 200  # The integer timestamp, not the dataframe index, identifies a row.
        full = combine(bn, by)
        self.assertEqual(len(full), 81)
        self.assertEqual(set(full.group), {"agree","opposite","flat","different","split","neither"})
        for name, frame in [("bn",bn), ("by",by)]:
            for col in frame.columns:
                key = "t" if col=="t" else name+"_"+col
                np.testing.assert_array_equal(full[key], frame[col])
        for r in full.itertuples():
            if r.bn_side and r.by_side:
                expected = "agree" if r.bn_side==r.by_side else "opposite"
            elif not (r.bn_side or r.by_side):
                expected = "neither"
            elif r.bn_trend!=r.by_trend:
                expected = "different"
            else:
                other = r.by_tilt if r.bn_side else r.bn_tilt
                expected = "split" if other else "flat"
            self.assertEqual(r.group, expected)
            self.assertEqual(r.side, 0 if expected=="opposite" else r.bn_side or r.by_side)
        keys = ["t","side","group"]
        pd.testing.assert_frame_equal(combine(by,bn)[keys], full[keys])

    def test_prefixes(self):
        bn, by = pair()
        full = combine(bn, by)
        for n in (1, 29, 43, 79):
            pd.testing.assert_frame_equal(combine(bn.iloc[:n],by.iloc[:n]), full.iloc[:n])

    def test_invalid_clocks(self):
        bn, by = pair()
        for broken in (by.drop(1), by.iloc[::-1], by.assign(t=by.t+1),
                       by.assign(t=by.t.replace(SLOT,0)), by.iloc[:0]):
            with self.assertRaises(ValueError):
                combine(broken, broken)
        for broken in (by.assign(t=by.t+SLOT), by.iloc[:-1], by.drop(columns="t")):
            with self.assertRaises(ValueError):
                combine(bn, broken)

    def test_invalid_signals(self):
        bn, by = pair()
        for col, value in (("side", 0), ("trend", 2), ("tilt", np.nan), ("side", 1)):
            broken = by.copy()
            broken.loc[0,col] = value  # First row is a valid short.
            with self.assertRaises(ValueError):
                combine(bn, broken)
        bad = by.copy()
        bad.loc[0, "tilt"] = 1  # Short signal despite opposite funding.
        with self.assertRaises(ValueError):
            combine(bad, by)


if __name__=="__main__":
    unittest.main()
