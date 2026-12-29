import numpy as np
import pandas as pd
from unittest import TestCase
from .refresh import crossover
from .common import START, M


def fit(n, j):
    weights = np.zeros(n+1)
    weights[1+j] = 1.
    return dict(up=list(weights), down=list(-weights), mean=[0.]*n, scale=[1.]*n)


class Update(TestCase):
    def case(self):
        p = np.full((240, 7), 10000, dtype=np.int64)
        p[:, 5] = 5000
        # At d+4 only the price features of X10 and X11 can see this movement.
        p[123, 1] = p[123, 3] = 10010
        m = np.zeros((240, 2), dtype=np.int64)
        # The new margin series at d-1 has a jump in short positions.
        m[119, 1] = 10**8
        k = START+120*M
        spec = dict(age=5, block=k, X=fit(15, 13), B=fit(9, 0))
        z = pd.DataFrame([dict(d=k, window="primary", arm="P", month="mock", block=k,
                               age=5, b=k-5*M, margin=1, score_X=0, X=0)])
        return p, m, z, spec

    def test_latest_allowed_and_first_forbidden(self):
        p, m, z, spec = self.case()
        u = crossover(p, m, z, spec, 5)
        self.assertEqual(u.loc[0, ["X00", "X10", "X01", "X11", "B1", "F1"]].to_list(),
                         [0, 0, -1, -1, 1, -1])
        p[124:] = -99999
        m[120:] = -1
        pd.testing.assert_frame_equal(u, crossover(p, m, z, spec, 5))

    def test_fast_does_not_read_slow(self):
        p, m, z, spec = self.case()
        u = crossover(p, m, z, spec, 2)
        self.assertEqual(u.loc[0, ["X00", "X10", "X01", "X11", "B1", "F1"]].to_list(), [0]*6)

    def test_missing_later_price_does_not_cancel_margin_only(self):
        p, m, z, spec = self.case()
        p[123, 4] = 0
        u = crossover(p, m, z, spec, 5)
        self.assertEqual(u.loc[0, ["X10", "X01", "X11", "B1", "F1"]].to_list(), [0, -1, 0, 0, 0])
