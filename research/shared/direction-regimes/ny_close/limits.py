"""Upper bounds from five aggregate categories. Never construct a clairvoyant trade list."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

from .design import ROOT, check, save, verify

NAMES = ("same","opposed","fast_only","slow_only","neither")


def partition(fast,slow):
    same = (fast==slow)&(fast!=0)
    opposed = (fast==-slow)&(fast!=0)
    fast_only = (fast!=0)&(slow==0)
    slow_only = (fast==0)&(slow!=0)
    neither = (fast==0)&(slow==0)
    flags = np.array([same,opposed,fast_only,slow_only,neither])
    check(np.all(flags.sum(axis=0)==1),"exclusive counts")
    return tuple(int(y) for y in flags.sum(axis=1))


def optimal(counts):
    # Correct on both, opposed assigned to fast / slow, fast only, slow only, zero.
    # No benefit to choosing an incorrect sign if the other clock is also wrong.
    a,b,c,d,e = counts
    hi = [a,b,b,c,d,e]
    matrix = np.array([[0,1,1,0,0,0],[-3,-3,7,-3,7,7],[-3,7,-3,7,-3,7]])
    cap = np.array([b,0,0])
    fit = milp(-np.ones(6),integrality=np.ones(6),bounds=Bounds(np.zeros(6),hi),
               constraints=LinearConstraint(matrix,-np.inf,cap),
               options={"mip_rel_gap":0.0,"presolve":False})
    check(fit.success and fit.mip_gap==0,"uncertified integer bound")
    x = np.rint(fit.x).astype(int)
    check((x>=0).all() and (x<=hi).all() and (matrix@x<=cap).all()
          and abs(x.sum()+fit.fun)<1e-6,"infeasible certificate")
    return int(x.sum())


def targets(m):
    valid = (m.entry!=0)&(m.end!=0)
    close = np.where(valid,np.sign(m.end-m.entry),0)
    first = np.where(m.entry>0,m.first_side,0)
    early = np.where((m.pre_sec<0)&m.hit_sec.between(300,1799),first,0)
    return {"end":close,"touch":first,"advance":early}


def run(market,dest):
    verify("CODE","LOCK","PRICE_CHECK")
    t = pd.read_csv(ROOT/"locked/calls.csv",usecols=["t","clock","window"])
    q = pd.read_csv(market/"quotes.csv.gz")
    joined = q.merge(t,on="t",validate="m:1")
    out = []
    for (w,clock),g in joined.groupby(["window","clock"]):
        a,b = [g[g.lag==lag].sort_values("t") for lag in (180,360)]
        check(np.array_equal(a.t.to_numpy(),b.t.to_numpy()) and a.t.is_unique,"same times")
        k = {"primary":30,"recent":6}[w]
        pair = targets(a),targets(b)
        for label in pair[0]:
            f,s = (x[label] for x in pair)
            counts = partition(f,s)
            count = optimal(counts)
            out.append(dict(window=w,clock=clock,target=label,slots=len(a),months=k,
                            **dict(zip(NAMES,counts,strict=True)),upper=count,
                            monthly_upper=count/k,required=20*k,feasible=int(count>=20*k)))
    save(pd.DataFrame(out),dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
