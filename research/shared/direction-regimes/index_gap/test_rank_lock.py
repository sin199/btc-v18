import unittest
from .rank_lock import assign
from .base import DAY,M


class PairLock(unittest.TestCase):
    def test_nearest_past_boundaries_and_reuse(self):
        a=10*DAY
        def row(t,passed,clocks="K",side=1,block=0):
            return dict(t=t,passed=passed,clocks=clocks,side=side,block=block)
        rows=[row(a-7*DAY-1,0),row(a-7*DAY+1,0),row(a-120*M,0,"KV"),
              row(a-100*M,0,side=-1),row(a-90*M,0,block=-1),row(a-60*M,0),
              row(a-M,0),row(a,1),row(a+1,1),row(a+2,1),row(a+59*M,1)]
        assign(rows)
        self.assertEqual([r["control"] for r in rows[-4:]],[a-60*M,a-7*DAY+1,0,a-M])
        self.assertEqual(rows[-2]["status"],"too_old")
