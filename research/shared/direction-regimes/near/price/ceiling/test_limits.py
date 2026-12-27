import unittest
from itertools import product
import numpy as np
from near.price.ceiling.check import guaranteed,largest
from near.price.ceiling.solve import best


class OptimalCounts(unittest.TestCase):
    def test_every_small_two_lag_population(self):
        # Brute-force counts of both, fast-only, slow-only and neither.
        pools=list(product(range(4),repeat=4))
        totals=np.array([[a+b+c+d,a+b,a+c,a] for a,b,c,d in pools])
        maxsize=[]
        for i,row in enumerate(pools):
            wins={}
            for a,b,c,d in product(*(range(n+1) for n in row)):
                k=a+b+c+d
                wins[k]=max(wins.get(k,0),a+min(b,c))
            for k,possible in wins.items():
                self.assertEqual(guaranteed(k,totals[i:i+1])[0],possible)
            maxsize.append(max(k for k in wins if 10*wins[k]>=7*k))
        self.assertEqual(largest(totals).tolist(),maxsize)

    def test_one_clock_one_choice(self):
        t=np.array([0,0,1800000,3600000])
        s=np.array([1,-1,-1,-1])
        wins=np.array([[1,0],[0,1],[1,1],[1,1]])
        self.assertEqual(best(t,s,wins,'fixed',need=2),1)
        self.assertEqual(best(t,s,wins,'pooled',need=2),1)

    def test_sixty_minutes_allowed(self):
        t=np.array([0,3600000])
        wins=np.ones((2,2),int)
        self.assertEqual(best(t,np.array([1,-1]),wins,'sides',need=2,minimum=1),2)
