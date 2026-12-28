"""Side-specific, joint-direction ceilings. Never save a hindsight roster."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

from .design import ROOT, check, verify, save
from .limits import targets

GOALS = ("end","touch","joint","advance")


def fit(rows,goal,floor,required,mode):
    """rows hold (original, end2, end5, touch2, touch5, lead2, lead5) signs."""
    check(mode in ("original","free","changes") and goal in GOALS,"unknown objective")
    check(floor>0 and required>=2*floor,"size requirements")
    fields = {"end":(1,2),"touch":(3,4),"joint":(1,2,3,4),"advance":(5,6)}[goal]
    count = Counter(tuple(r[j] if j in fields or j==0 else 0 for j in range(7))
                    for r in rows)
    check(len(count)>0 and all(r[0] in (-1,1) and set(r)<=set((-1,0,1))
                               for r in count),"signs")
    # Two integer counts per distinct answer type. Unused capacity is abstention.
    n = len(count)
    cap = np.array(list(count.values()))
    vals = np.repeat(np.array(list(count)),2,axis=0)
    sign = np.tile([1,-1],n)
    flip = (sign!=vals[:,0]).astype(int)
    top = np.repeat(cap,2)
    if mode=="original":
        top[flip==1] = 0
    matrix = list(-np.repeat(np.eye(n,dtype=int),2,axis=1))
    lower = list(-cap)
    for side in [1,-1]:
        which = (sign==side).astype(int)
        matrix.append(which)
        lower.append(floor)
        if goal in ("joint","end"):
            for j in (1,2):
                matrix.append(which*(10*(vals[:,j]==side)-7))
                lower.append(0)
    for j in fields:
        if j>2:
            matrix.append(10*(vals[:,j]==sign)-7)
            lower.append(0)
    if mode=="changes":
        matrix.append(np.ones(2*n,dtype=int))
        lower.append(required)
    A,b = np.array(matrix),np.array(lower)
    c = flip if mode=="changes" else -np.ones(2*n,dtype=int)
    result = milp(c,integrality=np.ones(2*n),bounds=Bounds(0,top),
                  constraints=LinearConstraint(A,b,np.inf),
                  options={"presolve":False,"mip_rel_gap":0.0})
    if result.status==2:
        return None
    check(result.success and result.mip_gap==0,"unproven integer objective")
    x = np.rint(result.x).astype(int)
    check((x>=0).all() and (x<=top).all() and (A@x>=b).all() and
          np.max(abs(result.x-x))<1e-6 and abs(result.fun-c@x)<1e-6,"integer certificate")
    return int(x@flip if mode=="changes" else x.sum())


def run(market,dest):
    verify("LOCK","PRICE_CHECK","JOINT_DESIGN","JOINT_CODE")
    roster = pd.read_csv(ROOT/"locked/calls.csv").set_index("t",verify_integrity=True)
    q = pd.read_csv(market/"quotes.csv.gz")
    labels = []
    for k in (180,360):
        path = q[q.lag==k].set_index("t",verify_integrity=True)
        check(set(path.index)==set(roster.index),"complete answers")
        labels.append(targets(path.loc[roster.index]))
    fields = [label[name] for name in ("end","touch","advance") for label in labels]
    roster = roster.assign(types=list(zip(roster.W,*fields,strict=True)))
    out = []
    for (w,clock),part in roster.groupby(["window","clock"]):
        floor,k = {"primary":(100,600),"recent":(20,120)}[w]
        for goal in GOALS:
            fixed,free,changes = [fit(part.types,goal,floor,k,code)
                                  for code in ("original","free","changes")]
            check((fixed or 0)<=(free or 0)<=len(part) and
                  ((free or 0)>=k)==(changes is not None) and
                  ((fixed or 0)>=k)==(changes==0),"incompatible optima")
            out.append(dict(window=w,clock=clock,goal=goal,slots=len(part),side_min=floor,need=k,
                            fixed_max=fixed,free_max=free,min_changes=changes))
    table = pd.DataFrame(out)
    for col in ("fixed_max","free_max","min_changes"):
        table[col] = table[col].astype("Int64")
    save(table,dest)
    print(table[table.clock=="15:50"].to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
