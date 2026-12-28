"""Optimistic upper bounds from completed minute OHLC, used only to reject hypotheses."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from .design import ROOT, LAGS, M, START, inputs, check, verify, save

GOALS = ["range_end","end","touch","advance"]


def possible(paths,prior,sides,lag):
    """Rows cover T..T+36 inclusive. Negative 'advance' means it is undefined."""
    check(lag in LAGS and paths.ndim==3 and paths.shape[1:]==(37,7)
          and paths.dtype==np.int64,"37 integer minutes required")
    d = np.asarray(sides,dtype=np.int64)
    prev = np.asarray(prior,dtype=np.int64)
    check(d.shape==prev.shape==(len(paths),) and np.all(abs(d)==1),"one side per issued slot")
    k,off = divmod(lag,60)
    o,h,l,c,v,b,n = paths.transpose((2,0,1))
    bad = ((l<=0)|(l>np.minimum(o,c))|(h<np.maximum(o,c))|(v<=0)|(b<0)|(b>v)|(n<=0)).any(1)
    lo = np.where(d==1,l[:,k],h[:,k])
    hi = np.where(d==1,h[:,k+30],l[:,k+30])
    wide = ((hi-lo)*d>0)|bad
    end = wide if off else (((o[:,k+30]-o[:,k])*d>0)|bad)
    # Bound the hypothetical barrier from a price favorable to the asserted sign.
    # Favorable hits may use either partial minute; adverse vetoes need a full minute.
    anchor = lo if off else o[:,k]
    size = 31 if off else 30
    u = h[:,k:k+size]*500>=anchor[:,None]*501
    vlow = l[:,k:k+size]*500<=anchor[:,None]*499
    favor = np.where(d[:,None]>0,u,vlow)
    veto = np.where(d[:,None]>0,vlow,u)
    if off:
        veto[:,[0,-1]] = False
    first = np.where(favor.any(1),favor.argmax(1),size)
    other = np.where(veto.any(1),veto.argmax(1),size)
    touch = ((first<size)&(first<=other))|bad
    if off:
        ahead = np.full(len(d),-1)
    else:
        clear = (h[:,:k].max(1)*500<prev*501)&(l[:,:k].min(1)*500>prev*499)
        ahead = ((touch&(first>=5)&clear)|bad|(prev<=0)).astype(int)
    check((~end|wide).all(),"terminal containment")
    return dict(unknown=bad.astype(int),range_end=wide.astype(int),end=end.astype(int),
                touch=touch.astype(int),advance=ahead)


def screened(p):
    table = pd.read_csv(ROOT/"locked/calls.csv")
    later = pd.read_csv(ROOT/"locked/refresh.csv.gz",usecols=["t","R"])
    x = table.merge(later,on="t",validate="1:1")
    j = (x.t.to_numpy()-START)//M
    check(j.min()>=1 and j.max()+37<=len(p),"date bounds")
    paths = p[j[:,None]+np.arange(37)]
    prev = p[j-1,3]
    parts = []
    for k in LAGS:
        for name in (["W","P","R"] if k==390 else ["W","P"]):
            used = x[name]!=0
            upper = possible(paths[used],prev[used],x.loc[used,name],k)
            parts.append(x.loc[used,["window","clock","t"]].assign(
                lag=k,method=name,d=x.loc[used,name],**upper))
    return pd.concat(parts,ignore_index=True)


def aggregate(records):
    fields = ["window","clock","method","lag"]
    metrics = []
    for name,part in (("all",records),("long",records[records.d==1]),("short",records[records.d==-1])):
        for goal in GOALS:
            group = part[part[goal]>=0].groupby(fields)
            result = group.agg(n=("t","size"),unknown=("unknown","sum"),upper=(goal,"sum")).reset_index()
            result["group"],result["metric"] = name,goal
            result["fraction"] = result.upper/result.n
            result["required"] = (7*result.n+9)//10
            result["min_corrections"] = (result.required-result.upper).clip(lower=0)
            result["max_keep"] = np.minimum(result.n,10*result.upper//7)
            metrics.append(result)
    return pd.concat(metrics,ignore_index=True)


def run(source,dest):
    verify("CODE","LOCK","FILTER_DESIGN","FILTER_CODE")
    p,_ = inputs(source)
    rows = screened(p)
    totals = aggregate(rows)
    dest.mkdir(exist_ok=False)
    save(rows,dest/"ceilings.csv.gz")
    save(totals,dest/"summary.csv")
    print(totals.query("window=='primary' and clock=='15:50' and method=='W'"
                       " and lag in [180,360] and group=='all'").to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
