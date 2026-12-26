"""Synthetic boundary tests only."""
import unittest
from decimal import Decimal as D
from freeze import select
from measure import boundary,amounts


class Tests(unittest.TestCase):
    def test_no_repeats_or_gap_fill(self):
        calls=[[1,1,1],[-1,-1,-1],[-1,-1,-1],[1,1,-1],[1,1,1],[-1,-1,-1],[-1,-1,-1],[1,1,1]]
        slots=[0,1,2,3,4,6,13,14]
        q=[(i*300000,i*300000+8000,d) for i,d in zip(slots,calls)]
        self.assertEqual(list(select(q)),[(1,0,0),(1,1,1),(1,0,0),(0,0,0),(1,1,0),(1,0,0),(1,0,0),(1,1,1)])

    def test_prefix_invariance(self):
        data=[(i*300000,i*300000+8000,[(-1)**i]*3) for i in range(22)]
        whole=list(select(data))
        for k in range(22):
            self.assertEqual(whole[:k],list(select(data[:k])))

    def test_id_and_window(self):
        a=dict(t=1000,price=80,previous_t=999,previous_trade_id=4,trade_id=5)
        self.assertEqual(boundary(1000,a),(1000,D(80)))
        self.assertEqual(boundary(1000,dict(a,t=16000)),(16000,D(80)))
        for key,num in [('previous_t',1000),('t',999),('t',16001),('trade_id',6)]:
            with self.assertRaises(AssertionError):
                boundary(1000,{**a,key:num})

    def test_fees(self):
        for side in [-1,1]:
            a=amounts((100,D(100)),(200,D(101)),side,{100:D(4),200:D('.01')})
            self.assertEqual(a['fund'],D(side))
            self.assertEqual(a['net'],D(99*side)-D('14.07'))
            self.assertEqual(a['stress'],D(99*side)-D('30.15'))


if __name__=='__main__':
    unittest.main()
