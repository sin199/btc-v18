"""Piecewise-constant differences and the best and worst case under bounded latency spread."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import check
from near.inputs import csv
from .source import ROOT, verify
from .ticks import portions, selected

BEGIN, LAST = 180000, 360000
END = LAST+1
WINDOW = 1800000
LIMITS = [0,1,5,10,15,30,60,90,120,180]


def pieces(time, price, gap_begin, gap_end, offset):
    """A trade at m is eligible from max(m-9999, previous distinct timestamp+1) through m."""
    keep = (time>=BEGIN+offset)&(time<LAST+offset+10000)
    tm = time[keep]-offset
    cost = price[keep]
    if not len(tm):
        return np.array([BEGIN]),np.array([0]),np.array([False])
    head = np.r_[True,tm[:-1]!=tm[1:]]
    tm, cost = tm[head],cost[head]
    floor = np.maximum(tm-9999,np.r_[BEGIN, tm[:-1]+1])
    gaps = gap_end-offset+1
    breaks = np.unique(np.r_[BEGIN,floor,tm+1,gaps])
    breaks = breaks[(breaks>=BEGIN)&(breaks<END)]
    j = floor.searchsorted(breaks,side="right")-1
    valid = (j>=0)&(breaks<=tm[j])
    value = np.where(valid,cost[j],0)
    # Closed [nominal,selected print] overlaps an ID jump bracket at either boundary.
    risk = (gap_begin.searchsorted(tm[j]+offset,side="right") >
            gap_end.searchsorted(breaks+offset,side="left")) & valid
    return breaks,value,risk


def timeline(raw, t, original, method):
    ms,price,direction,identifier = raw.T
    time = ms-t
    gap = np.diff(identifier)!=1
    before, after = time[:-1][gap],time[1:][gap]
    blocks = []
    for side in [original,-original]:
        for at, who in [(0,side),(WINDOW,-side)]:
            take = direction==who if method=="aggressor" else direction!=0
            blocks.append(pieces(time[take],price[take],before,after,at))
    left = np.unique(np.concatenate([b[0] for b in blocks]))
    costs = []
    touched = np.zeros(len(left),bool)
    for starts,values,risk in blocks:
        j = np.searchsorted(starts,left,side="right")-1
        costs.append(values[j])
        touched |= risk[j]
    def classify(a,b,d):
        bad = (a==0)|(b==0)
        return ((b-a)*d>0)&~bad,bad
    old, old_missing = classify(*costs[:2],original)
    new, new_missing = classify(*costs[2:],-original)
    diff = new.astype(int)-old.astype(int)
    length = np.diff(np.r_[left,END])
    assert_sum = int(length.sum())
    check(assert_sum==END-BEGIN and min(length)>0,"partition")
    keep = np.r_[True,(np.diff(diff)!=0)|(touched[:-1]!=touched[1:])]
    compact = left[keep]
    path = pd.DataFrame(dict(t=t,method=method,start_ms=compact,end_ms=np.r_[compact[1:]-1,LAST],
                             delta=diff[keep],flag=touched[keep].astype(int)))
    return path,(int(length[old_missing].sum()),int(length[new_missing].sum()))


def matrix(items):
    edges = np.unique(items.start_ms)
    grid, labels = [], []
    for _,g in items.groupby("t"):
        check(g.start_ms.iloc[0]==BEGIN and g.end_ms.iloc[-1]==LAST and
              np.array_equal(g.end_ms.to_numpy()[:-1]+1,g.start_ms.to_numpy()[1:]),"intervals")
        ix = g.start_ms.to_numpy().searchsorted(edges,side="right")-1
        grid.append(g.delta.to_numpy()[ix])
        labels.append(g.flag.to_numpy()[ix])
    return edges,np.stack(grid).T,np.stack(labels).T.astype(bool)


def bounds(edges,grid):
    """Minimum distance between two constant regions. A singleton permits zero spread."""
    ends = np.r_[edges[1:]-1,LAST]
    result = {}
    for i in range(len(edges)):
        upper = np.maximum.accumulate(grid[i:],axis=0).sum(1)
        lower = np.minimum.accumulate(grid[i:],axis=0).sum(1)
        widths = np.maximum(0,edges[i:]-ends[i])
        for lo,hi,width in zip(lower,upper,widths,strict=True):
            prev = result.get(width,(lo,hi))
            result[width] = (min(lo,prev[0]),max(hi,prev[1]))
    widths = np.array(sorted(result))
    lo = np.minimum.accumulate([result[x][0] for x in widths])
    hi = np.maximum.accumulate([result[x][1] for x in widths])
    def min_width(target):
        seen = np.flatnonzero(hi>=target)
        return int(widths[seen[0]]) if len(seen) else None
    def bound(w):
        at = widths.searchsorted(w,side="right")-1
        return int(lo[at]),int(hi[at])
    return bound,min_width(0),min_width(1)


def run(cache, dest):
    verify("SPREAD_PLAN","RECEIPT_RESULT","SPREAD_CODE")
    dest.mkdir()
    flips = selected().set_index("t")
    rows = pd.read_csv(ROOT/"receipt/events.csv").set_index(["t","method"])
    older = pd.read_csv(ROOT/"receipt/intervals.csv.gz")
    paths = []
    for t,raw in portions(cache):
        for method in ("first","aggressor"):
            f,missing = timeline(raw,t,int(flips.loc[t,"O"]),method)
            prev = rows.loc[(t,method)]
            check(missing==(prev.old_missing,prev.new_missing) and len(raw)==prev.n_ticks,"prices")
            count = f.end_ms-f.start_ms+1
            totals = [int(count[f.delta==d].sum()) for d in (1,-1,0)]
            check(totals==[prev.saved,prev.broke,prev.tie],"piecewise clock totals")
            check(f.delta.iloc[0]==prev.d180 and f.delta.iloc[-1]==prev.d360,"clock endpoints")
            paths.append(f)
    paths = pd.concat(paths,ignore_index=True)
    summary,span = [],[]
    for method,block in paths.groupby("method"):
        edges,grid,flags = matrix(block)
        check(grid.shape[1]==43,"all changes")
        weights = np.diff(np.r_[edges,END])
        prev = older[older.method==method]
        check(np.array_equal(np.repeat(grid.sum(1),weights),
                             np.repeat(prev.delta.to_numpy(),prev.total_ms.to_numpy())),"every millisecond")
        value,tie,win = bounds(edges,grid)
        for seconds in LIMITS:
            lo,hi=value(seconds*1000)
            span.append(dict(method=method,span_s=seconds,min_delta=lo,max_delta=hi))
        summary.append(dict(method=method,partitions=len(edges),tie_ms=tie,positive_ms=win,
                            affected_events=int(flags.any(0).sum()),affected_lags=int(weights[flags.any(1)].sum()),
                            event_milliseconds=int(weights@flags.sum(1)),max_at_risk=int(flags.sum(1).max()),
                            low_if_flagged=int(np.where(flags,-1,grid).sum(1).min()),
                            high_if_flagged=int(np.where(flags,1,grid).sum(1).max())))
    csv(paths,dest/"individual.csv.gz")
    csv(pd.DataFrame(span),dest/"widths.csv")
    csv(pd.DataFrame(summary),dest/"limits.csv")
    print(pd.DataFrame(summary).to_string(index=False))
    print(pd.DataFrame(span).to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
