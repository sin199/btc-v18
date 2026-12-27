from itertools import product
from unittest import TestCase
import numpy as np
from .count import lengths,limits
from .check import longest


class TimingTests(TestCase):
    def test_every_short_binary_history(self):
        for w in range(1,10):
            rows=list(product([True,False],repeat=w))
            mat=np.array(rows)
            expected=[max([0]+[r-l for l in range(w) for r in range(l+1,w+1)
                              if all(x[l:r])]) for x in rows]
            self.assertEqual(expected,[longest(x) for x in rows])
            self.assertEqual(expected,lengths(mat).tolist())
            target,_,width,totals=limits(mat)
            for k in range(1,w+1):
                self.assertEqual(totals[k-1],sum(any(all(s[j:j+k]) for j in range(w-k+1)) for s in rows))
            self.assertEqual(width,sorted(expected,reverse=True)[target-1])

    def test_one_delay_is_not_an_individual_choice(self):
        m=np.array([[1,0,1],[0,1,0],[1,0,0]],dtype=bool)
        target,common,width,totals=limits(m)
        self.assertEqual((target,common,width),(3,2,1))
        self.assertEqual(totals.tolist(),[3,0,0])

    def test_exact_threshold_and_jitter(self):
        for n in [6,7]:
            x=np.zeros((10,181),dtype=bool)
            x[:n,-31:]=True
            goal,common,width,total=limits(x)
            self.assertEqual((goal,common,width),(7,n,31 if n==7 else 0))
            self.assertEqual((total[30],total[31]),(n,0))

    def test_disjoint_first_and_endpoint(self):
        a=np.array([[1,1,0,0]],dtype=bool)
        b=~a
        self.assertEqual(limits(a)[2],2)
        self.assertEqual(limits(b)[2],2)
        self.assertEqual(limits(a&b)[2],0)

    def test_bad_group(self):
        for arr in [np.empty((0,3),bool),np.zeros((1,0),bool),np.ones((2,2),int)]:
            with self.assertRaises(ValueError):
                limits(arr)
