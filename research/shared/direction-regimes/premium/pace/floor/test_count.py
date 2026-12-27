"""Check each aggregate optimization against all sign assignments on small schedules."""
from itertools import product
import random
import unittest
from .count import direct, integer, lower


def brute(cases,minimum):
    high=-1
    best=None
    each=None
    for signs in product((-1,1),repeat=len(cases)):
        cost=sum(int(h and s!=d) for (h,s,x,y),d in zip(cases,signs))
        correct=lambda j,side:sum(r[j]==d for r,d in zip(cases,signs) if not side or side==d)
        hits=min(correct(j,0) for j in [2,3])
        if not cost:
            high=max(high,hits)
        if hits*10>=7*len(cases):
            best=cost if best is None else min(cost,best)
            if all(signs.count(y)>=minimum and correct(j,y)*10>=7*signs.count(y)
                   for j in [2,3] for y in [-1,1]):
                each=cost if each is None else min(cost,each)
    return high,best,each


class Limits(unittest.TestCase):
    def test_brute(self):
        rng=random.Random(271226)
        pool=list(product([True,False],[-1,1],[-1,0,1],[-1,0,1]))
        cases=[
            [(False,1,1,-1)]*4,
            [(True,1,-1,-1)]*5+[(True,-1,1,1)]*3,
            [(True,-1,1,1)]*3+[(False,1,-1,-1)]*2,
            [(False,1,1,0),(False,-1,0,-1),(True,1,1,-1)],
            [(True,1,1,1)]*3+[(True,1,-1,-1)]*2,
            [(True,1,1,1)]*7+[(True,-1,-1,-1)]*3]
        cases.extend(rng.choices(pool,k=rng.randrange(3,9)) for _ in range(38))
        for group in cases:
            with self.subTest(pairs=group):
                ref=brute(group,1)
                self.assertEqual(direct(group)['weaker_ceiling'],ref[0])
                calc=tuple(integer(group,k,1) for k in ['ceiling','total','side'])
                self.assertEqual(calc,ref)

    def test_exact_threshold(self):
        self.assertEqual(lower(600,420,420,600),0)
        self.assertEqual(lower(600,419,420,600),4)
        self.assertEqual(lower(603,344,354,600),261)
        for n in range(5,30):
            for x in range(n+1):
                m=lower(n,x,n,20)
                self.assertGreaterEqual(10*(x+m),7*(n+m))
                if m and n+m>20:
                    self.assertLess(10*(x+m-1),7*(n+m-1))
