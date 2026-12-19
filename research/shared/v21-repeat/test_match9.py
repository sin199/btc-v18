"""Synthetic matching tests. No market or trade results required."""
import unittest

import pandas as pd

from match9 import pairs

H = 3_600_000
D = 24*H
NAMES = ["t", "control_t", "weight", "age_ratio", "vol_ratio", "adx_diff"]


def row(t, episode, chosen=False, prior=1, age=6, vol=.02, adx=33.2):
    return dict(t=t, episode=episode, age=age, vol=vol, adx=adx,
                chosen=chosen, prior=prior)


class TestMatching(unittest.TestCase):
    def test_same_episode_other_clock_and_ineligible_controls(self):
        frame = pd.DataFrame([row(0,1,True), row(D,1), row(2*D+8*H,2),
                              row(3*D,3,prior=0), row(4*D,4,True), row(5*D,5)])
        out = pairs(frame)
        self.assertEqual(list(out.itertuples(index=False,name=None)),
                         [(0,5*D,1.,1.,1.,0.), (4*D,D,.5,1.,1.,0.), (4*D,5*D,.5,1.,1.,0.)])

    def test_symmetric_inclusive_limits_and_outside(self):
        frame = pd.DataFrame([row(0,0,True),
                              row(D,1,age=4,vol=.03,adx=25.7),
                              row(2*D,2,age=9,adx=40.7),
                              row(3*D,3,age=10),
                              row(4*D,4,age=3),
                              row(5*D,5,vol=.03000001),
                              row(6*D,6,vol=.013),
                              row(7*D,7,adx=25.6999999)])
        self.assertEqual(list(pairs(frame).itertuples(index=False,name=None)),
                         [(0,D,.5,1.5,1.5,7.5), (0,2*D,.5,1.5,1.,7.5)])

    def test_control_reuse_across_years_and_prior_independence(self):
        frame = pd.DataFrame([row(0,1,True,prior=0), row(D,2,True,prior=3),
                              row(400*D,3), row(800*D,4,True)])
        out = pairs(frame)
        self.assertEqual(out.t.tolist(), [D,800*D])
        self.assertEqual(out.control_t.tolist(), [400*D,400*D])
        self.assertEqual(out.weight.tolist(), [1.,1.])
        # A post-decision column and file ordering cannot change matches.
        shuffled = frame.assign(unused=[None,1,2,3]).iloc[::-1]
        pd.testing.assert_frame_equal(out, pairs(shuffled))

    def test_empty_or_undefined_no_fabricated_match(self):
        frame = pd.DataFrame([row(0,1,True), row(D,2,vol=0),
                              row(2*D,3,adx=float("nan")), row(3*D,4,prior=0)])
        for g in (frame,frame.iloc[:0],frame.iloc[:1],frame.iloc[1:]):
            result = pairs(g)
            self.assertEqual(list(result),NAMES)
            self.assertTrue(result.empty)


if __name__ == "__main__":
    unittest.main()
