import unittest
import numpy as np
import pandas as pd
from market import CUTS, M, START
from filter_signals import inputs, past_label
from settle import tag, captured


class Replay(unittest.TestCase):
    def setUp(self):
        self.a = np.full((100,7),10000,dtype='int64')
        self.price = self.a[:,0].copy()
        self.bad = np.zeros(100,bool)
        self.delays = np.zeros(100,int)
        self.t = CUTS[0]+10*M

    def outcome(self, side=1):
        dates = self.t+np.array([3,33])*M
        return tag(self.t,3,side,self.a,(self.price,self.delays,self.bad),
                   (dates,np.array([100.,2.])))

    def test_hit(self):
        self.a[18,1] = 10020
        self.assertEqual(self.outcome()['first'],5)
        self.assertEqual(self.outcome()['touch'],1)
        self.a[18,2] = 9980
        self.assertEqual(self.outcome()['touch'],0)
        self.a[11,2] = 9980
        self.assertEqual(self.outcome()['fresh'],0)
        self.bad[20] = True
        self.assertEqual(self.outcome()['first'],-2)

    def test_missing(self):
        self.assertEqual(self.outcome()['first'],-1)
        self.assertEqual(self.outcome()['actual'],0)
        self.price[43] = 0
        self.assertTrue(np.isnan(self.outcome()['net14']))

    def test_settlement(self):
        self.price[43] = 10020
        self.assertEqual(self.outcome()['net14'],4)
        self.assertEqual(self.outcome(-1)['net14'],-32)

    def test_no_future(self):
        t = START+70*M
        x = inputs(self.a,self.a,t,1,2.)
        self.a[71:] *= 9
        self.assertEqual(x,inputs(self.a,self.a,t,1,2.))
        q = pd.DataFrame(dict(t=[self.t],side=[1]))
        self.price[[43,46]] += 1
        self.assertEqual(int(past_label(q,self.t+38*M,self.price)[0]),1)
        self.price[46] = 0
        self.assertEqual(int(past_label(q,self.t+38*M,self.price)[0]),0)
        with self.assertRaises(ValueError):
            past_label(q,self.t+30*M,self.price)

    def test_lead_limits(self):
        q = pd.DataFrame(dict(t=[self.t],side=[1]))
        w = pd.DataFrame(dict(touch=self.t+np.array([7,8,33,34,16])*M,side=[1,1,1,1,-1]))
        self.assertEqual(captured(q,w,3),2)


if __name__ == '__main__':
    unittest.main()
