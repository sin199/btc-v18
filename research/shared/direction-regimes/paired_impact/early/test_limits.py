"""Tiny complete enumerations including missing data and disagreement across receipt times."""
from collections import Counter
from itertools import product
import unittest
import pandas as pd

from .limits import solve
from .audit_limits import bounds, max_kept, validate


def brute(rows, floor, minimum):
    answer = {"overall":None,"split":None,"repair":None}
    for d in product([1,-1,0],repeat=len(rows)):
        active = [(r,x,y,z) for (r,x,y),z in zip(rows,d,strict=True) if z]
        n = len(active)
        if not n:
            continue
        def passes(g):
            return len(g)>=minimum and all(10*sum(a[i]==a[3] for a in g)>=7*len(g) for i in [1,2])
        flips = sum(r!=z for r,_,_,z in active)
        if not flips and passes(active):
            answer["overall"] = max(answer["overall"] or 0,n)
        if not all(passes([a for a in active if a[3]==s]) for s in (-1,1)):
            continue
        if not flips:
            answer["split"] = max(answer["split"] or 0,n)
        if n>=floor:
            answer["repair"] = min(answer["repair"] if answer["repair"] is not None else n,flips)
    return answer


class Limits(unittest.TestCase):
    def test_enumerated(self):
        points = [(1,1,1),(-1,-1,-1),(1,1,-1),(-1,0,1),(1,0,0),(-1,1,1),
                  (1,-1,-1),(1,-1,1)]
        for i in range(len(points)):
            a = (points*2)[i:i+5]+[points[i]]
            book = Counter(a)
            table = pd.DataFrame([(*s,n) for s,n in book.items()],columns=["d","fast","slow","n"])
            for floor in (3,6):
                ref = brute(a,floor,1)
                self.assertEqual(max_kept(book),ref["overall"] or 0)
                upper = [max_kept(book,s) for s in (-1,1)]
                self.assertEqual(sum(upper) if min(upper)>0 else None,ref["split"])
                low = bounds(book,floor,1)
                if ref["repair"] is not None:
                    self.assertIsNotNone(low)
                    self.assertLessEqual(low,ref["repair"])
                for task,opt in ref.items():
                    out = solve(table,task,floor,1)
                    if opt is None:
                        self.assertIsNone(out)
                    else:
                        witness = dict(zip(book,out.tolist(),strict=True))
                        self.assertEqual(validate(book,witness,task,1,floor),opt)

    def test_single_delay_is_not_enough(self):
        self.assertEqual(max_kept({(1,-1,1):20,(1,1,-1):20}),0)
        self.assertEqual(max_kept({(1,1,1):7,(-1,0,0):5}),10)


if __name__=="__main__":
    unittest.main()
