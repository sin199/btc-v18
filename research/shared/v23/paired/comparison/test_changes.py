"""A change in the signed prediction is distinct from a reversal in the market."""
import unittest

from build import prior_sides, select
from workbook import call


class ChangesTest(unittest.TestCase):
    def setUp(self):
        self.a = dict(bar=0,issued=2000,start_t=1200,start_id='9',
                      ends=[dict(state='pending',sides=[1,-1]),dict(state='missing',sides=[-1,-1])])
        self.b = dict(bar=300000,issued=302000,start_t=301990,start_id='10')

    def test_uses_signed_side_before_selection_or_outcome(self):
        x = dict(self.b,sides=[-1,1],spaced=True,prior_sides=prior_sides(self.a,self.b,0))
        self.assertEqual(select([self.a,x],'spaced'),[x])
        self.assertEqual([call(x,i) for i in range(3)],['改判跌','改判涨',''])
        x.update(prior_sides=prior_sides(self.a,self.b,1),sides=[-1,-1],actual=0)
        self.assertEqual([call(x,i) for i in range(2)],['再次判跌','再次判跌'])
        x.update(prior_sides=[1,-1],sides=[1,1])
        self.assertEqual([call(x,i) for i in range(2)],['再次判涨','改判涨'])

    def test_does_not_bridge_start_or_gap(self):
        for prev in (None,dict(state='missed')):
            self.assertIsNone(prior_sides(prev,self.b,0))
        self.assertEqual(call(dict(sides=[1]),0),'无前条')
        self.assertEqual(call(dict(state='missed'),0),'')

    def test_requires_adjacent_fresh_quotes(self):
        for key,value in dict(bar=600000,issued=2000,start_id='9',start_t=1199).items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                prior_sides(self.a,dict(self.b,**{key:value}),0)
