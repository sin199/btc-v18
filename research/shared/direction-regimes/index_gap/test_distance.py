"""Small exhaustive subsets for the fixed-sign timing bounds."""
from itertools import product
import unittest
from .distance import solve,simple,OBJECTIVES


def exhaustive(data,goal,low,k):
    metrics={n:[] for n in OBJECTIVES}
    for mask in product((0,1),repeat=len(data)):
        keep=[r for r,b in zip(data,mask,strict=True) if b]
        ok=True
        for d in (-1,1):
            side=[r for r in keep if r[1]==d]
            if len(side)<low or any(sum(r[i] for r in side)*10<len(side)*7 for i in (2,3)):
                ok=False
        for i in {"end":(),"joint":(4,5),"early":(6,7)}[goal]:
            if sum(r[i] for r in keep)*10<7*len(keep):
                ok=False
        if not ok:
            continue
        metrics["max_calls"].append(len(keep))
        if len(keep)<k:
            continue
        changes=[b-r[0] for r,b in zip(data,mask,strict=True)]
        metrics["min_add"].append(changes.count(1))
        metrics["min_drop"].append(changes.count(-1))
        metrics["min_churn"].append(sum(map(abs,changes)))
    return {n:(max(v) if n=="max_calls" else min(v)) if v else None for n,v in metrics.items()}


class Distance(unittest.TestCase):
    def test_small_exact(self):
        rows=[(1,1,1,1,1,1,1,1),(0,1,1,1,1,1,0,0),(1,-1,1,1,1,0,1,0),(0,-1,1,1,1,1,1,1),
              (0,-1,1,1,0,1,0,0),(1,1,0,1,1,1,1,0),(1,-1,0,0,0,0,0,0),(1,1,1,1,1,1,1,0)]
        for goal in ("end","joint","early"):
            for pool,k in ((rows,4),(rows,7),(rows[:2],2)):
                target=exhaustive(pool,goal,1,k)
                for objective,wanted in target.items():
                    self.assertEqual(solve(pool,goal,1,k,objective),wanted,(goal,k,objective))

    def test_joint_addition_floor(self):
        v=[(1,1,1,1,1,0,1,0),(0,-1,1,1,1,1,0,0),(0,-1,0,1,0,1,0,1),
           (0,1,1,0,1,0,0,0),(0,1,1,1,0,1,0,0)]
        r=simple(v,4,"joint")
        self.assertEqual((r["gap2"],r["gap5"],r["double_outside"],r["addition_floor"]),(2,3,1,4))
