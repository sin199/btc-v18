"""All 180,001 nominal receipt milliseconds. No price or direction is optimized."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.inputs import csv
from near.archive import check
from premium.files import require_files
from .source import ROOT, verify
from .ticks import portions, selected

LAGS = np.arange(180000,360001,dtype="int64")
HORIZON = 1800000
CONVENTIONS = ["first", "aggressor"]


def quote(x, times, side):
    if side:
        x = x[x[:,2]==side]
    if not len(x):
        return np.zeros((len(times),2),dtype=np.int64)
    pos = np.searchsorted(x[:,0],times,side="left")
    v = x[np.minimum(pos,len(x)-1),:2]
    bad = (pos==len(x)) | (v[:,0]-times>=10000)
    v[bad] = 0
    return v


def delta(a,b,d):
    present = (a[:,1]>0) & (b[:,1]>0)
    return present & ((b[:,1]-a[:,1])*d>0), ~present


def scores(x, start, d, ref):
    for side, name in [(0,"first"),(d,"aggressor")]:
        a = quote(x,start,side)
        b = quote(x,start+HORIZON,-side)
        if not side:
            check(np.array_equal(ref[["entry_ms","entry"]],a[::1000]) and
                  np.array_equal(ref[["end_ms","end"]],b[::1000]),"archived endpoints")
            c,e = a,b
        else:
            c = quote(x,start,-side)
            e = quote(x,start+HORIZON,side)
        old, miss0 = delta(a,b,d)
        new, miss1 = delta(c,e,-d)
        yield name, new.astype(int)-old.astype(int), miss0, miss1


def intervals(name, delta):
    cuts = np.r_[0,np.flatnonzero(np.diff(delta))+1,len(delta)]
    return pd.DataFrame(dict(method=name,start_ms=LAGS[cuts[:-1]],end_ms=LAGS[cuts[1:]-1],
                             total_ms=np.diff(cuts),delta=delta[cuts[:-1]]))


def run(cache,dest):
    verify("LOCK","RESULTS","RECEIPT_PLAN","TICKS_CODE","RECEIPT_CODE")
    require_files("ARRIVAL_GRID")
    dest.mkdir()
    old = selected().set_index("t")
    earlier = pd.read_csv(ROOT.parent/"premium/arrival/grid.csv.gz").set_index("t")
    trace = {k:np.zeros(len(LAGS),int) for k in CONVENTIONS}
    events,summary,steps = [],[],[]
    for t,x in portions(cache):
        sign = int(old.at[t,"O"])
        ref = earlier.loc[t].sort_values("lag")
        check(np.array_equal(ref.lag,LAGS[::1000]//1000),"lag order")
        for method,gap,miss0,miss1 in scores(x,t+LAGS,sign,ref):
            trace[method] += gap
            events.append(dict(t=t,method=method,original=sign,n_ticks=len(x),
                               saved=int((gap>0).sum()),broke=int((gap<0).sum()),tie=int((gap==0).sum()),
                               old_missing=int(miss0.sum()),new_missing=int(miss1.sum()),
                               low=int(gap.min()),high=int(gap.max()),mean=float(gap.mean()),
                               d180=int(gap[0]),d360=int(gap[-1])))
    events = pd.DataFrame(events)
    sec = pd.read_csv(ROOT/"results/seconds.csv.gz").query("panel=='H' and window=='primary'")
    comparison = sec.pivot(index="lag",columns="model",values="right")
    check(np.array_equal(trace["first"][::1000],comparison.X-comparison.O),"second-level differences")
    for method,x in trace.items():
        f = events[events.method==method]
        check(len(f)==43 and (f.saved+f.broke+f.tie==len(LAGS)).all(), "all votes")
        steps.append(intervals(method,x))
        summary.append(dict(method=method,common_lags=len(LAGS),min_delta=x.min(),max_delta=x.max(),
                            mean_delta=x.mean(),mean_pp=x.mean()*100/603,improved=(x>0).sum(),
                            tied=(x==0).sum(),worse=(x<0).sum(),d180=x[0],d360=x[-1],
                            always_saved=f.low.gt(0).sum(),always_broke=f.high.lt(0).sum(),
                            variable=f.low.ne(f.high).sum(),independent_min=f.low.sum(),independent_max=f.high.sum(),
                            old_missing=f.old_missing.sum(),new_missing=f.new_missing.sum()))
    summary = pd.DataFrame(summary)
    csv(events,dest/"events.csv")
    csv(summary,dest/"summary.csv")
    csv(pd.concat(steps,ignore_index=True),dest/"intervals.csv.gz")
    print(summary.to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
