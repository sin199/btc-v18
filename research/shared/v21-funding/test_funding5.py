"""Synthetic funding-clock, eligibility and prefix checks."""
import unittest

import numpy as np
import pandas as pd

from funding5 import SLOT, TOL_BP, select

T = 1_728_000_000_000


def grid(trends):
    t = pd.Index(T+np.arange(len(trends))*3*SLOT, name="t")
    return pd.DataFrame({"trend": trends, "extra": 42}, index=t)


def tape(normal=0., recent=0.):
    return pd.Series(np.r_[np.full(90, normal), np.full(3, recent)]/10000,
                     index=T+np.arange(-93, 0)*SLOT)


class FundingFilter(unittest.TestCase):
    def test_exact_windows_and_units(self):
        # 45 rates of each kind. The median of the two middle rates is 2 bp.
        x = tape(1.)
        x.iloc[45:90] = .0003
        x.iloc[-3:] = [.0001, .0005, -.0003]
        out = select(grid([1]), x.iloc[::-1]).iloc[0]
        self.assertAlmostEqual(out.normal_bp, 2)
        self.assertAlmostEqual(out.recent_bp, 1)
        self.assertEqual((out.tilt, out.side, out.why), (1, 1, "pass"))

    def test_direction_and_ties(self):
        for side in (1, -1):
            x = tape(0., -side*2*TOL_BP)
            for trend, why in [(side, "pass"), (-side, "mismatch"), (0, "no_trend")]:
                out = select(grid([trend]), x).iloc[0]
                self.assertEqual((out.tilt, out.side, out.why),
                                 (side, side if trend==side else 0, why))
            for distance in (0., TOL_BP/2, TOL_BP):
                out = select(grid([side]), tape(0., -side*distance)).iloc[0]
                self.assertEqual((out.tilt, out.side, out.why), (0, 0, "flat_rates"))

    def test_gaps_duplicates_and_invalid_values(self):
        x = tape(1., 0.)
        for n in (1, 2, 3, 4, 50, 93):
            slot = T-n*SLOT
            # Same row count but an extra older rate cannot replace this slot.
            shifted = x.rename(index={slot:T-94*SLOT})
            for bad in (shifted, pd.concat([x, x.loc[[slot]]]), x.mask(x.index==slot),
                        x.mask(x.index==slot, np.inf)):
                out = select(grid([1]), bad).iloc[0]
                self.assertEqual((out.side, out.tilt, out.why), (0, 0, "missing_rates"))
                self.assertEqual(pd.isna(out.normal_bp), n>=4)
                self.assertEqual(pd.isna(out.recent_bp), n<=3)

    def test_truncation_and_window_expiry(self):
        rng = np.random.default_rng(2105)
        labels = grid([1, -1, 0, 1, -1])
        x = pd.Series(rng.normal(size=112)/10000, index=T+np.arange(-94, 18)*SLOT)
        x = x.drop(T-93*SLOT)
        full = select(labels, x)
        pd.testing.assert_frame_equal(full[labels.columns], labels)
        self.assertEqual(full.why.iloc[0], "missing_rates")
        self.assertFalse(full.why.iloc[1:].eq("missing_rates").any())
        for t in labels.index:
            prefix = select(labels.loc[:t], x[x.index<t])
            pd.testing.assert_frame_equal(prefix, full.loc[:t], check_exact=True)
            altered = x.mask(x.index>=t, -1.)
            pd.testing.assert_frame_equal(select(labels.loc[:t], altered), prefix, check_exact=True)


if __name__=="__main__":
    unittest.main()
