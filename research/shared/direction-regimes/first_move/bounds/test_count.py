from itertools import combinations_with_replacement,product
import unittest
import numpy as np
from .count import analyze,limit,new_times


def enumerate_choices(pairs):
    result=[0]*(len(pairs)+1)
    for choices in product([-1,0,1],repeat=len(pairs)):
        count=sum(bool(d) for d in choices)
        score=min(sum(s!=0 and s==q[j] for s,q in zip(choices,pairs,strict=True)) for j in [0,1])
        result[count]=max(result[count],score)
    return result


class Feasibility(unittest.TestCase):
    def test_all_five_classes(self):
        for n in range(1,6):
            for pairs in combinations_with_replacement([(1,1),(1,0),(0,-1),(1,-1),(0,0)],n):
                b,x,y,c,_=analyze(*np.array(pairs).T)
                actual=enumerate_choices(pairs)
                for j in range(n+1):
                    self.assertEqual(limit(b,x,y,c,j),actual[j])
                    need=next(r for r in range(j+1) if (r+actual[j-r])*10>=j*7)
                    self.assertEqual(new_times(b,x,y,c,n,j),need)

    def test_competing_delays(self):
        self.assertEqual(limit(0,0,0,5,5),2)
        self.assertEqual(limit(1,0,2,0,2),1)
        self.assertEqual(limit(2,0,0,0,1),1)
