"""Checks for the independent signed-score audit, no exchange requests."""
import unittest
from itertools import product
from decimal import Decimal
import direction_check as d


class DirectionTest(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(len(d.FUTURE),120)
        self.assertEqual(len(d.COMMON),48)
        self.assertEqual(len(d.BEFORE),94)
        self.assertEqual(list(d.BEFORE)+list(d.FUTURE),list(d.D3))
        self.assertLess(d.FUTURE[-1]+90_000+3600_000+15_000,d.COMMON[0])

    def test_ranks(self):
        self.assertIsNone(d.auc([(1,1),(2,0)]))
        self.assertEqual(d.auc([(1,1),(1,-1)]),.5)
        self.assertEqual(d.auc([(0,1),(1,-1)]),0)
        for z in product([Decimal('-.1'),Decimal(0),Decimal('0.1')],repeat=5):
            pairs = list(zip(z,[1,-1,-1,1,0]))
            expected = [int(x>y)+.5*int(x==y)
                        for x,a in pairs for y,b in pairs if a==1 and b==-1]
            self.assertEqual(d.auc(pairs),sum(expected)/len(expected))

    def test_drift_and_reversals(self):
        rows = [dict(recent=x,prior=y,actual=z,sides=[-1,1,x],scores=[-.1,.4,.3*x])
                for x,y,z in [(1,1,1),(1,-1,-1),(-1,-1,-1),(-1,1,1),
                              (1,1,1),(1,-1,0),(1,-1,None)]]
        m = d.measure(rows)
        self.assertEqual(m['verified'],6)
        self.assertEqual(m['flat'],1)
        self.assertEqual(m['d1']['balanced'],.5)
        self.assertEqual(m['d2']['balanced'],.5)
        self.assertEqual(m['d3']['reversed'],0)
        self.assertEqual(m['d3']['followed'],3)
        self.assertEqual(m['condition']['equal_weight_difference'],1.)
        good = {'60':m}
        sparse = {'60':d.measure(rows[:2])}
        self.assertIsNone(sparse['60']['condition']['equal_weight_difference'])
        self.assertTrue(d.support(good,good,True))
        self.assertFalse(d.support(good,sparse,True))
        self.assertIsNone(d.support(good,good,False))

    def test_selection_before_scoring(self):
        rows = [dict(issued=i*300000,due=i*300000+3600000,actual=None if not i else -1)
                for i in range(30)]
        self.assertEqual([r['issued'] for r in d.spaced(rows)],[0,3900000,7800000])
