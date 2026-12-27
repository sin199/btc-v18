"""Evaluate exactly one direction per anchor under common and idiosyncratic latency."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from ..train import ROOT,OLD,DIRECTIONS,verify
from premium.files import check,csv,require_files

LAGS=np.arange(180,361)
CONTROLS=DIRECTIONS[3:]


def outcomes(a):
    valid=a.entry.gt(0)
    at_end=np.where(valid&a.end.gt(0),np.sign(a.end-a.entry),0)
    first=np.where(valid&a.hit_sec.between(0,1799),a.side,0)
    return {'end':at_end,'first':first}


def stability(y,d):
    good=y*d[:,None]>0
    edges=good[:,0]&good[:,-1]
    all_seconds=good.all(axis=1)
    possible=(y!=0).all(axis=1)&(y==y[:,0,None]).all(axis=1)
    check(not (all_seconds&~possible).any(),'upper bound')
    return dict(both=int(edges.sum()),interior_loss=int((edges&~all_seconds).sum()),
                robust=int(all_seconds.sum()),oracle=int(possible.sum()))


def run(dest):
    verify('DELAY_SCOPE','DELAY_CODE','LOCK','RESULTS')
    require_files('ARRIVAL_GRID')
    dest.mkdir()
    a=pd.read_csv(OLD/'premium/arrival/grid.csv.gz')
    votes=pd.read_csv(ROOT/'locked/votes.csv.gz')
    a=a[a.t.isin(votes.t)].sort_values(['t','lag'])
    times=np.sort(votes.t.to_numpy())
    check(np.array_equal(a.t,np.repeat(times,len(LAGS))) and
          np.array_equal(a.lag,np.tile(LAGS,len(times))),'identical coverage')
    trace=[]
    totals=[]
    diff=[]
    for (w,p),sub in votes.groupby(['window','panel']):
        ordered=sub.sort_values('t')
        rows=a[a.t.isin(ordered.t)]
        check(np.array_equal(rows.t.values[::len(LAGS)],ordered.t),'time alignment')
        for metric,truth in outcomes(rows).items():
            label=truth.reshape(len(sub),len(LAGS))
            key=dict(window=w,panel=p,metric=metric,n=len(sub))
            counts={}
            for name in DIRECTIONS:
                d=ordered[name].values
                score=(label*d[:,None]>0).sum(0)
                counts[name]=score
                totals.append(dict(**key,model=name,low=int(min(score)),high=int(max(score)),
                                   **stability(label,d)))
            best=np.maximum.reduce([counts[x] for x in CONTROLS])
            trace.append(pd.DataFrame(dict(**key,lag=LAGS,**counts,best=best)))
            for opponent,z in [('O',counts['O']),('E',counts['E']),('best',best)]:
                gap=counts['J']-z
                diff.append(dict(**key,against=opponent,wins=sum(gap>0),ties=sum(gap==0),
                                 losses=sum(gap<0),min_delta=min(gap),max_delta=max(gap)))
    csv(pd.concat(trace,ignore_index=True),dest/'seconds.csv.gz')
    csv(pd.DataFrame(totals),dest/'stability.csv')
    contrasts=pd.DataFrame(diff)
    csv(contrasts,dest/'contrasts.csv')
    print(contrasts.query("window!='early' and against=='O'").to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
