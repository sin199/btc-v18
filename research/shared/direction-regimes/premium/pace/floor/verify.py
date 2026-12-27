"""Independent integer proof by enumerating bin counts, with no optimizer or score-table input."""
from collections import Counter
from itertools import product
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ...files import check,dump,HERE,PARENT,utc,require_files
from near.archive import pinned

RANGES=[(1,1),(1,-1),(-1,1),(-1,-1)]


def schedules():
    f=pd.read_csv(HERE/'locked/selected.csv').query("window=='primary'")
    base=f[f.P_act==1]
    sign=lambda d:int(d>0)-int(d<0)
    maps=dict(P={r.t:(True,sign(r.P)) for r in base.itertuples()},
              F={r.t:(True,sign(r.D) or sign(r.P)) for r in base.itertuples()},
              R={r.t:(True,sign(r.D)) for r in f[f.R_act==1].itertuples()})
    h=pd.read_csv(PARENT/'delivery/selection.csv').query('screen==1')
    maps['H']={r.t:(True,r.direction) for r in h.itertuples() if r.t<utc('2026-06-01')}
    a=pd.read_csv(HERE/'pace/merged.csv').query("window=='primary' and reason=='send'")
    for rule,y in a.groupby('rule'):
        maps[rule]={r.t:(r.source=='H',r.direction) for r in y.itertuples()}
    q=pd.concat([pd.read_csv(source) for source in [
        HERE/'market/quotes.csv.gz',pinned('spot/prints/results/quote.csv.gz')]],ignore_index=True)
    q=q[q.lag.isin([180,360])]
    prices={(r.t,r.lag):sign(r.end-r.entry) if r.entry and r.end else 0 for r in q.itertuples()}
    check(len(prices)==len(q),'unique endpoints')
    return {k:[(*v,prices[t,180],prices[t,360]) for t,v in z.items()] for k,z in maps.items()}


def ceiling(cases):
    # Try every possible split of the conflicting new directions between the two delays.
    a=b=count=extra=conflict=0
    x=y=0
    for orig,s,i,j in cases:
        if orig:
            a+=int(i==s)
            b+=int(j==s)
            count+=1
        else:
            extra+=1
            if i*j<0:
                conflict+=1
            else:
                x+=int(bool(i))
                y+=int(bool(j))
    best=max(min(a+x+t,b+y+conflict-t) for t in range(conflict+1))
    ideal=0
    while count+ideal<600 or 10*(min(a,b)+ideal)<7*(count+ideal):
        ideal+=1
    return best,ideal


def exact(cases,side=False,minimum=100):
    # Four main bins (fast sign, slow sign). Enumerate degenerate outcomes separately.
    n=len(cases)
    zeros=[q for q in cases if q[2]*q[3]==0]
    check(len(zeros)<=10,'enumeration is intended for the registered cohorts only')
    bins=Counter((q[2],q[3]) for q in cases)
    cap=np.array([bins[k] for k in RANGES])
    old=np.array([sum(int(h and d==1 and (i,j)==k) for h,d,i,j in cases) for k in RANGES])
    free=np.array([sum(int(not h and (i,j)==k) for h,d,i,j in cases) for k in RANGES])
    # Choose total proposed longs k and longs a from the (++), non-flat bin.
    k=np.arange(n+1)[:,None]
    a=np.arange(int(cap[0])+1)
    best=n+1
    for chosen in product([-1,1],repeat=len(zeros)):
        cost=sum(int(h and s!=d) for (h,s,i,j),d in zip(zeros,chosen))
        m=k-chosen.count(1)
        def required(axis,negative):
            long=sum(int(d==1 and r[axis]==1) for r,d in zip(zeros,chosen))
            short=sum(int(d==-1 and r[axis]==-1) for r,d in zip(zeros,chosen))
            if side:
                return np.maximum((7*k+9)//10-long,m-negative+(7*(n-k)+9)//10-short)
            return ((7*n+9)//10+m-negative-long-short+1)//2
        # With m assigned longs among regular outcomes, a+b (or a+c) long hits
        # implies negative - (m-a-b) (or negative - (m-a-c)) short hits.
        b=np.maximum(0,required(2,cap[2]+cap[3])-a)
        c=np.maximum(0,required(3,cap[1]+cap[3])-a)
        additional=m-a-b-c
        valid=(m>=a)&(m-a<=cap[1:].sum())&(b<=cap[1])&(c<=cap[2])&(additional>=0)
        if side:
            valid&=(k>=minimum)&(k<=n-minimum)
        # At an allocation l the minimum original flips cost is distance to [old,old+free].
        # Residual choices have marginal costs -1, 0, +1. Take them in that order.
        val=cost+np.maximum(0,old[0]-a)+np.maximum(0,a-old[0]-free[0])
        discounts=0
        neutral=0
        for j,u in [(1,b),(2,c),(3,0)]:
            lower=np.maximum(0,old[j]-u)
            upper=np.maximum(0,u-old[j]-free[j])
            val=val+lower+upper
            discounts+=lower
            neutral+=np.maximum(0,old[j]+free[j]-np.maximum(u,old[j]))
        value=val-np.minimum(additional,discounts)+np.maximum(0,additional-discounts-neutral)
        if valid.any():
            best=min(best,int(value[valid].min()))
    return best if best<=n else None


def run(out):
    require_files('FLOOR_RESULTS','MARKET','LOCK','PACE_LOCK')
    source=schedules()
    ref=pd.read_csv(HERE/'pace/floor/results/minimum.csv')
    check(set(ref.model)==set(source) and len(ref)==8,'fixed schedules')
    states=pd.read_csv(HERE/'pace/floor/results/counts.csv')
    rec={}
    for row in ref.itertuples():
        cases=source[row.model]
        z=states[states.model==row.model]
        check(Counter(cases)=={(bool(r.original),r.direction,r.fast,r.slow):r.n for r in z.itertuples()},
              'independent grouping')
        limit,ideal=ceiling(cases)
        base,strict=exact(cases),exact(cases,True)
        check((limit,ideal,base,strict)==(row.weaker_ceiling,row.would_need_perfect,row.total_min_changes,
                                          row.side_min_changes),('bounds',row.model))
        rec[row.model]=dict(n=len(cases),neutral_rows=sum(int(x*y==0) for a,b,x,y in cases),
                            weaker_ceiling=limit,would_need_perfect=ideal,
                            total_min_changes=base,side_min_changes=strict)
    dump(rec,out)
    print('Independent bin-count solutions',len(rec))


if __name__=='__main__':
    run(Path(sys.argv[1]))
