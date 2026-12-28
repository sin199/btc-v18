"""All three decisions for each day in small artificial calendars."""
from itertools import product
from random import Random
import unittest

from .joint import fit, GOALS


def enumerated(xs,goal,floor,k):
    fixed,free,edits = [],[],[]
    for actions in product((-1,1,0),repeat=len(xs)):
        take = [(d,row) for d,row in zip(actions,xs,strict=True) if d]
        n = len(take)
        valid = True
        for side in (-1,1):
            group = [row for d,row in take if d==side]
            if len(group)<floor:
                valid = False
                break
            if goal in ("joint","end"):
                for j in (1,2):
                    if 10*sum(row[j]==side for row in group)<7*len(group):
                        valid = False
        if goal!="end":
            for j in ((5,6) if goal=="advance" else (3,4)):
                if 10*sum(row[j]==d for d,row in take)<7*n:
                    valid = False
        if valid:
            mistakes = sum(row[0]!=d for d,row in take)
            free.append(n)
            if not mistakes:
                fixed.append(n)
            if n>=k:
                edits.append(mistakes)
    return max(fixed,default=None),max(free,default=None),min(edits,default=None)


def examples():
    z = (1,1,1,1,1,1,1)
    b = tuple(-x for x in z)
    yield [z,b,z,b,z,b,z],2,6
    yield [(1,*b[1:]),z,z,(1,*b[1:])],2,4
    yield [z,b,(1,1,-1,-1,-1,0,-1),(-1,-1,-1,0,0,0,0)],1,4
    yield [(1,0,0,0,0,0,0)]*4,1,4
    yield [z,b,(1,1,1,-1,-1,0,0),(-1,-1,-1,1,1,0,0)],1,4
    rng = Random(21450)
    for n in range(3,8):
        for _ in range(4):
            def one():
                a,b,c,d = rng.choices([-1,-1,1,1,0],k=4)
                return (rng.choice([-1,1]),a,b,c,d,rng.choice([0,c]),rng.choice([0,d]))
            yield [one() for _ in range(n)],1,n-1


class Combined(unittest.TestCase):
    def test_exhaustive_small_calendars(self):
        for rows,m,k in examples():
            for goal in GOALS:
                value = tuple(fit(rows,goal,m,k,mode) for mode in ("original","free","changes"))
                self.assertEqual(value,enumerated(rows,goal,m,k))

    def test_precision_without_rounding(self):
        for q in (6,7):
            rows = [(s,s,s,s if i<q else 0,s if i<q else 0,0,0)
                    for s in [-1,1] for i in range(10)]
            self.assertEqual(fit(rows,"joint",5,20,"changes"),0 if q==7 else None)
            self.assertEqual(fit(rows,"joint",5,20,"original"),20 if q==7 else 17)


if __name__=="__main__":
    unittest.main()
