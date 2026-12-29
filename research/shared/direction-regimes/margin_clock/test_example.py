from unittest import TestCase
from decimal import Decimal
import numpy as np

from .example import recover, evaluate
from .model import base_x, extended, score


class Trace(TestCase):
    def test_raw_trace_matches_vectorized_forecast(self):
        p = np.array([[6000000+i, 6000021+i, 5999980+i, 6000001+i,
                       1500+i, 1000-i, 100] for i in range(61)], dtype=np.int64)
        positions = {s: [int(1e10)+k*i**2 for i in range(61)]
                     for s, k in (("long", -5353), ("short", 1218111))}
        series = [(h, l, c, Decimal(int(v))/1000, Decimal(int(b))/1000) for _, h, l, c, v, b, _ in p]
        net, factors = recover(series, positions)
        self.assertEqual(net, (-5353-1218111)*(60**2-45**2))
        d = np.array([61])
        x = base_x(p, d)
        y = extended(x, np.array(list(positions.values())).T, d, 1)
        rng = np.random.default_rng(481)
        for name, w in [("B", x), ("X", y)]:
            n = w.shape[1]
            np.testing.assert_allclose(w[0], factors[name], atol=1.e-12, rtol=0.)
            fit = dict(mean=[1.]*n, scale=[2.]*n, up=rng.normal(size=n+1).tolist(),
                       down=rng.normal(size=n+1).tolist())
            self.assertEqual(evaluate(factors[name], fit), int(score(w, fit)[0]))
