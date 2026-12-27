"""Independently binary-search the first crossing using a table of power-of-two ranges."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from near.archive import pinned
from spot.prints.collect import windows as old_windows
from ..files import HERE,check,dump,require_files
from ..tape import windows


def alternate(x,t):
    offsets=np.arange(180,361)
    times=x[:,0]
    present=times>0
    known=np.r_[times[present],np.iinfo('int64').max]
    values=np.r_[x[present,1],0]
    def quote(s):
        ms=t+s*1000
        j=np.searchsorted(known,ms)
        return np.where(known[j]<ms+10000,known[j],0),np.where(known[j]<ms+10000,values[j],0)
    a,p=quote(offsets)
    b,q=quote(offsets+1800)
    upper=(p*501+499)//500
    lower=(p*499)//500
    high=[x[:,2]]
    low=[np.where(present,x[:,3],np.iinfo('int64').max)]
    for i in range(10):
        dist=1<<i
        high.append(np.maximum(high[i][dist:],high[i][:-dist]))
        low.append(np.minimum(low[i][dist:],low[i][:-dist]))
    pos=offsets.copy()
    for i in range(10,-1,-1):
        block=1<<i
        use=pos+block<=offsets+1800
        idx=np.where(use,pos,0)
        passes=use&(high[i][idx]<upper)&(low[i][idx]>lower)
        pos[passes]+=block
    reached=(p>0)&(pos<offsets+1800)
    first=np.where(reached,pos-offsets,-1)
    side=np.where(reached,(high[0][pos]>=upper).astype(int)-(low[0][pos]<=lower),0)
    return np.column_stack((offsets,p,q,a,b,first,side))


def check_prices(new,old,table):
    lookup={t:i for i,t in enumerate(table.t.unique())}
    data=table.drop(columns=['t']).values.reshape(-1,181,7)
    seen=set()
    def verify(t,x):
        check(t not in seen,'duplicate time')
        seen.add(t)
        check(np.array_equal(alternate(x,t),data[lookup[t]]),('path disagreement',int(t)))
    f,x=windows(new)
    for t,a in zip(f.t,x,strict=True):
        verify(t,a)
    del f,x
    ts,x=old_windows(old,pinned('spot/prints/rollup.csv'),'perp',2170)
    for t,a in zip(ts,x,strict=True):
        if t in lookup:
            verify(t,a)
    check(seen==set(lookup),'unseen prices')


def verify_stats(table):
    ts=table.t.unique()
    check(np.array_equal(table.t,np.repeat(ts,181)),'time ordering')
    positions={v:i for i,v in enumerate(ts)}
    first=table.side.values.reshape(-1,181)
    end=np.where((table.entry>0)&(table.end>0),np.sign(table.end-table.entry),0).reshape(-1,181)
    folder=HERE/'arrival/results'
    alerts=pd.read_csv(folder/'detail.csv.gz')
    summary=pd.read_csv(folder/'summary.csv')
    shifts=pd.read_csv(folder/'trace.csv.gz')
    old=pd.read_csv(HERE/'first/results/pairs.csv').query("control=='original'")
    known=pd.read_csv(HERE/'first/results/states.csv.gz').query("lag==180")
    check(not alerts.duplicated(['model','t']).any(),'duplicate alerts')
    for model in summary.model.unique():
        a=alerts[alerts.model==model]
        b=known[known.model==model]
        check(dict(zip(a.t,a.direction))==dict(zip(b.t,b.direction)),'source list')
    counts=0
    for row in summary.itertuples():
        sub=alerts[(alerts.window==row.window)&(alerts.model==row.model)]
        if row.side!='all':
            sub=sub[sub.direction==(1 if row.side=='long' else -1)]
        check(row.n==len(sub)>0,'denominator')
        idx=[positions[t] for t in sub.t]
        direction=sub.direction.values[:,None]
        f=first[idx]*direction
        z=end[idx]*direction
        r=shifts[(shifts.window==row.window)&(shifts.model==row.model)&(shifts.side==row.side)]
        check(r.lag.tolist()==list(range(180,361)),'lag coverage')
        for direct,value in [(f==1,r.same),(f==-1,r.opposite),(z==1,r.right)]:
            check(np.array_equal(direct.sum(axis=0),value.to_numpy()),'per-second counts')
        lo=f.min(1)
        hi=f.max(1)
        pair=f[:,0]+f[:,-1]==2
        both=z[:,0]+z[:,-1]==2
        cases={'both_first':pair,'always_first':lo==1,'hidden_opposite':pair&(lo==-1),
               'hidden_unresolved':pair&(lo==0),'both_signed':(lo==-1)&(hi==1),
               'both_end':both,'always_end':z.min(1)==1,'hidden_end':both&(z.min(1)!=1),
               'stable_both':(z.min(1)==1)&(lo==1)}
        for name,flag in cases.items():
            check(np.array_equal(flag,sub[name]) and int(flag.sum())==getattr(row,name),'rollup '+name)
        ref=old[(old.window==row.window)&(old.model==row.model)&(old.side==row.side)].iloc[0]
        check((row.both_first,row.both_end)==(ref.both_first,ref.both_terminals),'previous extremes')
        counts+=len(r)
    check(counts==len(shifts),'trace size')
    return len(alerts),len(summary),counts


def run(cache,old,out):
    require_files('ARRIVAL_GRID','ARRIVAL_RESULTS','FIRST_RESULTS','RECEIPTS')
    table=pd.read_csv(HERE/'arrival/grid.csv.gz')
    check_prices(cache,old,table)
    n,s,z=verify_stats(table)
    a=dict(paths=table.t.nunique(),price_pairs=len(table),delays=181,
           scheduled_alerts=n,side_and_window_groups=s,per_second_groups=z)
    dump(a,out)
    print(a)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
