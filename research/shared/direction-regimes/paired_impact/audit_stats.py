"""Reconstruct the paired descriptive intervals and selection limits from signed endpoint counts."""
from pathlib import Path
from fractions import Fraction
import json
import math
import sys
import numpy as np
import pandas as pd
from .independent import HOME,DIRECT,read,same,output,demand,verify_files

SIMPLE = ["short","long","fade15","move15","spot","perp","fade_perp","fade_spot"]


def bounds(stat,p):
    samples = sorted(stat)
    def value(x):
        pos = (len(samples)-1)*x
        k = math.floor(pos)
        return samples[k]+(pos-k)*(samples[k+1]-samples[k])
    return value(p),value(1-p)


def resample(matrix,idx):
    # Directly expand the month array, never forming a frequency table.
    return np.column_stack([a[idx].sum(axis=1) for a in matrix.T])


def intervals():
    tab = pd.read_csv(DIRECT/"monthly.csv")
    g = tab[(tab.clock=="K")&(tab.window=="primary")]
    names = ["X","O","A","J",*SIMPLE]
    pick = np.random.default_rng(28122620).choice(18,size=(20000,18),replace=True)
    expected = {(r["metric"],r["reference"]):r for r in read(DIRECT/"intervals.csv")}
    size = g[g.method=="X"].sort_values("month").n.to_numpy()
    n = size[pick].sum(1)
    demand(len(size)==18 and size.sum()==420 and len(expected)==9,"bootstrap parameters")
    positives = 0
    for field in ["right_180","right_360","both_early"]:
        obs = np.array([g[g.method==name].sort_values("month")[field] for name in names]).T
        sample = resample(obs,pick)
        sums = obs.sum(0)
        for j in ([1] if field=="both_early" else [1,2,3,4]):
            name = names[j] if j<4 else "best_simple"
            r = expected.pop((field,name))
            observed = sums[j] if j<4 else sums[4:].max()
            sim = sample[:,j] if j<4 else sample[:,4:].max(axis=1)
            lo,hi = bounds((sample[:,0]-sim)/n,.05/18)
            for k,v in dict(lower=lo,upper=hi,difference=(sums[0]-observed)/sum(size),n=sum(size),
                            X=sums[0],ref=observed).items():
                same((field,name,k),r[k],v)
            positives += int(lo>0)
    demand(not expected,"missing statistic")
    return positives


def attainable(together,left,right,maximum):
    # For each possible guaranteed number of correct signs, find the fewest
    # retained observations required. Feasibility is monotone in this number.
    minimum = [m+max(0,m-together) for m in range(together+min(left,right)+1)]
    return np.searchsorted(minimum,np.arange(1,maximum+1),side="right")-1


def selection():
    raw = pd.read_csv(DIRECT/"ledger.csv.gz",usecols=["window","clock","method","t",
                                                      "issued","lag","right","truth"])
    raw = raw[raw.issued&raw.lag.isin([180,360])]
    keys = ("window","clock","method")
    ref = {tuple(r[k] for k in keys):r for r in read(DIRECT/"ceilings.csv")}
    expected = len(ref)
    for k,g in raw.groupby(list(keys)):
        a = g[g.lag==180].sort_values("t")
        b = g[g.lag==360].sort_values("t")
        demand(a.t.tolist()==b.t.tolist(),k)
        n = len(a)
        f,s = a.right.to_numpy(),b.right.to_numpy()
        joint = int((f&s).sum())
        l,r = int((f&~s).sum()),int((s&~f).sum())
        counts = attainable(joint,l,r,n)
        required = 360 if k[0]=="primary" else 120
        pass70 = np.flatnonzero(10*counts>=7*np.arange(1,n+1))
        best = max(range(required,n+1),key=lambda i:Fraction(int(counts[i-1]),i),default=None)
        signs = a.truth.to_numpy()*b.truth.to_numpy()
        target = ref.pop(k)
        checks = dict(n=n,min_required=required,both_right=joint,fast_only=l,slow_only=r,
                      neither=n-joint-l-r,conflicts=(signs<0).sum(),unresolved=(signs==0).sum(),
                      max_size_at_70=int(pass70[-1])+1 if len(pass70) else 0,best_size=best,
                      upper_at_min=counts[required-1]/required if best else None,
                      upper_any=counts[best-1]/best if best else None,
                      marginal_bound=min(1,min(f.sum(),s.sum())/required) if best else None)
        for field,value in checks.items():
            same((k,field),target[field],value)
    demand(not ref,"selection rows")
    return expected


def run(dest=None):
    verify_files(HOME,"RESULTS")
    positives = intervals()
    count = selection()
    tab = pd.read_csv(DIRECT/"summary.csv")
    x = tab[(tab.clock=="K")&(tab["mode"]=="first")&(tab.method=="X")&
            (tab.window=="primary")&tab.lag.isin([180,360])]
    ok = all(int(r.n)>=(360 if r.group=="all" else 90) for r in x.itertuples())
    correct = all(10*r.right>=7*r.n for r in x.itertuples())
    fixes = list(read(DIRECT/"corrections.csv"))
    wait = [int(r["gain"])>int(r["loss"]) for r in fixes if r["window"]=="primary" and
            r["method"]=="X" and r["reference"]=="O" and r["clock"]=="K" and
            r["group"]=="all" and int(r["lag"])==int(r["ref_lag"])+30]
    test = dict(frequency=ok,direction=correct,paired=positives==9,equal_wait=all(wait))
    demand(len(wait)==2 and len(x)==6 and json.loads((DIRECT/"decision.json").read_text())==
           dict(checks=test,passes_all=all(test.values()),simulation_only=True),"decision mismatch")
    output(dict(selection_bounds=count,intervals=9,resampled_months=360000,
                lower_above_zero=positives,mismatches=0),dest)


if __name__=="__main__":
    run(*sys.argv[1:])
