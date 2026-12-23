"""Toy executions only exercise invariants. They never enter market reports."""
import unittest
from arrival import np,pd,value,MIN


class Receipt(unittest.TestCase):
    def one(self,wait=0,delta=1000,side=1,bad=False):
        t = 7200000
        b = pd.DataFrame(dict(t=np.arange(t-22*5*MIN,t+5*MIN,5*MIN),open=100,close=101))
        m = np.tile([1000000,1020000,990000,1010000],(180,1))
        g = pd.DataFrame([dict(t=t,j=22,side=side)])
        a = t+89000
        x = a+15*MIN
        tape = pd.DataFrame(dict(before_id=[4,10],id=[5,11],before_ms=[a-1,x-1],
                                 ms=[a+wait,x],px=[1000000,1100000 if bad else 1000000+delta]),
                            index=[a,x])
        cash = {a:.02,x:.01,x+1:.06}
        return value(g,b,m,cash,tape,89).iloc[0]

    def test_exact_bound_and_signs(self):
        r = self.one(wait=5000)
        self.assertTrue(r.right and r.trend5 and r.long and not r.fade5)
        self.assertAlmostEqual(r.gross,10)
        self.assertAlmostEqual(r.fund,1)
        self.assertAlmostEqual(r.net,9-7*2.001)
        self.assertTrue(self.one(delta=-500,side=-1).right)
        self.assertTrue(self.one(delta=0).flat)
        self.assertFalse(self.one(delta=0).right)

    def test_unknown(self):
        for r in [self.one(wait=5001),self.one(bad=True)]:
            self.assertTrue(r.unavailable and np.isnan(r.net))
            self.assertFalse(r.right or r.fade5 or r.long or r.short)


if __name__=='__main__':
    unittest.main()
