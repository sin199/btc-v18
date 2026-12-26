import unittest
import numpy as np
import pandas as pd
from observe import path
from score import covering, month_comparison, BENCH
from market import MIN


class Paths(unittest.TestCase):
    def test_equal_threshold_and_ambiguous(self):
        x=np.array([10000,10000,10000,10000])
        hi=np.array([[10020,10022],[10019,10030],[10022,10013],[10012,10019]])
        lo=np.array([[9990,9980],[9980,9980],[9980,9990],[9981,9999]])
        i,s=path(x,hi,lo)
        self.assertEqual(i.tolist(),[0,0,0,-1])
        self.assertEqual(s.tolist(),[1,-1,0,0])

    def test_inclusive_receipt(self):
        z=pd.DataFrame({'t':np.array([60,120])*MIN,'side':[1,-1]})
        w=pd.DataFrame({'touch':np.array([65,67,92,93,127])*MIN,'side':[1,1,1,-1,1]})
        row=next(covering(z,w,2))
        self.assertEqual(row,dict(side=0,n=5,same=2,reverse=1,miss=2))

    def test_controls(self):
        a=pd.DataFrame(dict(month=['A','A','A','B','B'],side=[1,1,-1,-1,-1],
                            choice=[1,-1,1,1,0],right=[True,False,True,False,False],F_side=[1]*5))
        for b in BENCH:
            a['hit_'+b]=[True,True,False,False,True]
        a['hit_down']=[False,False,True,True,True]
        v=month_comparison(a,['A','B'],np.array([[2,0],[1,1],[0,2]]))
        self.assertEqual(v['n'],3)
        self.assertEqual(v['uniform'],1.5)
        self.assertEqual(v['vs_strong'],0)
        self.assertLess(v['low'],0)
        self.assertGreater(v['high'],0)


if __name__=='__main__':
    unittest.main()
