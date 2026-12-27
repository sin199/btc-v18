from itertools import product
import unittest
import numpy as np
from .measure import differences,ceilings


class Suspect(unittest.TestCase):
    def test_uncertain_prices_are_shared(self):
        old=np.array([1,1,1,-1])
        new=np.array([1,-1,1,1])
        marks=np.array([[1,0],[-1,1],[0,-1],[1,1]])
        flag=np.array([True,True,False,False])
        result=differences(marks,old,new,flag)
        for j in [0,1]:
            spread=[]
            for a,b in product([-1,0,1],repeat=2):
                y=marks[:,j].copy()
                y[:2]=[a,b]
                spread.append(int(sum(y==new))-int(sum(y==old)))
            self.assertEqual((min(spread),max(spread)),(result['diff_lo'][j],result['diff_hi'][j]))

    def test_unpriced_rows(self):
        y=np.array([[1,1],[1,0],[-1,1],[0,0]])
        res=ceilings(y,np.array([True,False,False,True]),4)
        self.assertEqual((res['oracle'],res['oracle_lo'],res['oracle_hi']),(1,0,2))
        self.assertEqual((res['pess_cap'],res['opt_cap']),(1,3))
