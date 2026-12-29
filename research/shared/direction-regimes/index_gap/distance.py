"""Optimistic lower bounds on changes of timing. Never output a label-selected schedule."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.optimize import Bounds,LinearConstraint,milp

from .base import HERE,verify,check,save

OBJECTIVES=("max_calls","min_add","min_drop","min_churn")


def solve(records,goal,low,k,objective):
    """Input rows: currently kept, side, correct end 2/5, correct first 2/5, correct early 2/5."""
    check(objective in OBJECTIVES and goal in ("end","joint","early") and low>0 and k>=2*low,
          "invalid program")
    data=Counter()
    for v in records:
        used,d,e2,e5,f2,f5,a2,a5=v
        data[used,d,e2,e5,*((a2,a5) if goal=="early" else (f2,f5) if goal=="joint" else (0,0))]+=1
    cap=np.asarray(list(data.values()),dtype=np.int64)
    selected,side,end2,end5,pre2,pre5=np.array(list(data),dtype=np.int64).T
    check(np.isin(side,[-1,1]).all(),"unsigned row")
    a=[]
    b=[]
    for sign in (-1,1):
        side_mask=(side==sign).astype(int)
        a.extend((side_mask,(end2*10-7)*side_mask,(end5*10-7)*side_mask))
        b.extend((low,0,0))
    if goal!="end":
        a.extend((pre2*10-7,pre5*10-7))
        b.extend((0,0))
    if objective!="max_calls":
        a.append(np.ones(len(data),int))
        b.append(k)
    coeff={"max_calls":-np.ones(len(data),int),"min_add":1-selected,"min_drop":-selected,
           "min_churn":1-2*selected}[objective]
    A,B=np.array(a),np.array(b)
    result=milp(coeff,integrality=np.ones(len(data)),bounds=Bounds(0,cap),
                constraints=LinearConstraint(A,B,np.inf),options={"presolve":False,"mip_rel_gap":0.})
    if result.status==2:
        return None
    check(result.success and result.mip_gap==0,"incomplete objective")
    z=np.rint(result.x).astype(int)
    check((z>=0).all() and (z<=cap).all() and (A@z>=B).all() and
          np.max(np.abs(result.x-z))<1e-6 and abs(result.fun-z@coeff)<1e-6,"integer feasibility")
    dropped=(cap-z)@selected
    added=z@(1-selected)
    return int(dict(max_calls=z.sum(),min_add=added,min_drop=dropped,min_churn=added+dropped)[objective])


def simple(records,k,metric):
    r=(7*k+9)//10
    i=4 if metric=="joint" else 6
    p=sum(x[i] for x in records)
    q=sum(x[i+1] for x in records)
    keep2=sum(x[i] for x in records if x[0])
    keep5=sum(x[i+1] for x in records if x[0])
    both=sum(x[i]*x[i+1] for x in records if not x[0])
    a,b=max(0,r-keep2),max(0,r-keep5)
    return dict(need_each=r,pool2=p,pool5=q,kept2=keep2,kept5=keep5,gap2=a,gap5=b,
                double_outside=both,addition_floor=max(a,b,a+b-both),
                upper_one_lag=10*min(p,q)//7,enough=int(min(p,q)>=r))


def run(dest):
    verify("TIMING_LOCK","TIMING_RESULTS","TIMING_CHECKS","DISTANCE_DESIGN")
    table=pd.read_csv(HERE/"timing-results/ledger.csv.gz")
    locked=pd.read_csv(HERE/"timing-lock.csv").set_index("t",verify_integrity=True)
    output=[]
    notes=[]
    for w,k,low in (("primary",600,100),("recent",120,20)):
        u=table[(table.method=="U")&(table.window==w)]
        fast,slow=(u[u.lag==l].set_index("t",verify_integrity=True) for l in (180,360))
        check(fast.d.equals(slow.d) and fast.d.equals(locked.loc[fast.index,"old"]),"old direction")
        for tag in ("Z","F","O"):
            present=locked.loc[fast.index,tag+"_sent"].ne(0).astype(int)
            data=list(zip(present,fast.d,fast.right,slow.right,fast["first"],slow["first"],
                          fast.lead,slow.lead,strict=True))
            for goal in ("end","joint","early"):
                solutions={j:solve(data,goal,low,k,j) for j in OBJECTIVES}
                possible=(solutions["max_calls"] or 0)>=k
                check(all((solutions[j] is not None)==possible for j in OBJECTIVES[1:]),"inconsistent feasibility")
                intro=dict(window=w,from_gate=tag,goal=goal,pool=len(data),current=int(present.sum()),
                           side_min=low,needed=k)
                output.append(dict(**intro,**solutions,possible=int(possible)))
                if goal!="end":
                    bound=simple(data,k,goal)
                    if possible:
                        check(solutions["min_add"]>=bound["addition_floor"] and
                              solutions["max_calls"]<=bound["upper_one_lag"],"necessary condition")
                    notes.append(dict(**intro,**bound))
    dest.mkdir()
    table=pd.DataFrame(output)
    for j in OBJECTIVES:
        table[j]=table[j].astype("Int64")
    save(table,dest/"distance.csv")
    save(pd.DataFrame(notes),dest/"necessary.csv")
    print(len(output)*len(OBJECTIVES),"bounds")


if __name__=="__main__":
    run(Path(sys.argv[1]))
