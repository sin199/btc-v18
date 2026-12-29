"""Unit-test fixtures have no role in any public performance counts."""
import unittest
import numpy as np

from .millis_ticks import resolve
from .millis_grade import estimates,by_side,limit
from .audit_millis import forward,retain
from hashlib import sha256


class ClockAudit(unittest.TestCase):
    def test_ties_gaps_first_and_last(self):
        rng=np.random.default_rng(220012)
        arrivals=np.r_[180000,180000,180001,190001,360000,369999,1980000,1980000,2160000,
                       rng.integers(180000,280000,70),rng.integers(1980000,2170000,40)]
        prices=rng.integers(9500,10500,len(arrivals))
        pairs=sorted(zip(arrivals.tolist(),prices.tolist(),strict=True),key=lambda z:z[0])
        check=forward(0,pairs)
        result,seconds=resolve(0,[(*x,False,False) for x in pairs])
        self.assertEqual(result["path_sha"],sha256(check.tobytes()).hexdigest())
        np.testing.assert_array_equal(check[::1000],seconds)
        self.assertLess(result["valid_ms"],180001)
        self.assertEqual(result["valid_ms"],sum(result[n] for n in ("flat_ms","higher_ms","lower_ms")))

    def test_caps(self):
        for n in range(1,80):
            for right in range(n+1):
                self.assertEqual(retain(n,right),int(limit(right,n)))
        self.assertEqual(int(by_side(64,70,100,100,100)),0)
        self.assertEqual(int(by_side(70,70,100,100,100)),200)

    def test_different_sign_best_delay(self):
        # Counting each side's best common second separately would overstate the joint bound.
        sides=np.array([1]*3+[-1]*3)
        hit=np.array([[True,False]]*3+[[False,True]]*3)
        g,b=estimates(sides,hit,hit,hit.any(axis=1),1)
        self.assertEqual(b["common_keep"],0)
        self.assertEqual(b["independent_keep"],6)
        self.assertEqual(g[0]["per_alert_sec"],6)
        self.assertEqual(g[0]["common_sec"],3)
