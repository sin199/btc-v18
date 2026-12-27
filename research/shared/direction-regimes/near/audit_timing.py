"""Resummarize every second of receipt timing and paired bootstrap bounds, without scorer imports."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from near.audit_scores import HERE,MODELS,calls,demand,verify,confirm


def latency(root):
    first=root==HERE
    path=root/'delay' if first else root/'results'
    prefix='' if first else 'timing_'
    refs=(pd.read_csv(root/'market/all_seconds.csv.gz')
          .set_index(['t','lag']).sort_index())
    entry=refs.entry.unstack()
    end=refs.end.unstack()
    demand(entry.columns.tolist()==list(range(180,361)) and end.shape==entry.shape,'delay coverage')
    tags=(['clock','scope'] if first else [])+['model','path']
    table=pd.read_csv(path/('summary.csv' if first else 'timing.csv')).set_index(tags+['side']).sort_index()
    detail=pd.read_csv(path/(prefix+'rows.csv.gz'))
    trace=pd.read_csv(path/(prefix+'trace.csv.gz')).set_index(tags).sort_index()
    details=points=agg=0
    for key,g in detail.groupby(tags,sort=False):
        t,s=calls(root,key[:-1])
        demand(np.array_equal(g.t,t) and np.array_equal(g.side,s),'latency direction')
        a=entry.loc[t].to_numpy()
        b=end.loc[t].to_numpy()
        if key[-1]=='same_end':
            b=np.repeat(b[:,:1],181,axis=1)
        valid=(a!=0)&(b!=0)&(s[:,None]!=0)
        hit=(np.sign(b-a)==s[:,None])&valid
        yes=hit.sum(1)
        lost=(valid&~hit).sum(1)
        missing=181-yes-lost
        left=hit[:,0]
        right=hit[:,-1]
        calculations=dict(correct=yes,missing=missing,first=left,last=right,always=yes==181,never=lost==181,
                      mixed=(yes>0)&(lost>0),hidden=left&right&(lost>0),
                      gained=~left&valid[:,0]&(yes>0),lost=left&(lost>0))
        for name,array in calculations.items():
            verify(g[name],array*1,(key,name))
        time=trace.loc[key]
        verify(time.lag,np.arange(180,361),key)
        verify(time.n,len(t),key)
        verify(time.right,hit.sum(0),key)
        verify(time.missing,len(t)-valid.sum(0),key)
        details+=len(g)
        points+=len(time)
        for sign,label in [(0,'all'),(1,'long'),(-1,'short')]:
            mask=(s==sign) if sign else np.ones(len(t),bool)
            if not np.any(mask):
                continue
            h=hit[mask].sum(0)
            expected={k:v[mask].sum() for k,v in calculations.items()}
            expected.update(n=mask.sum(),rate=h.sum()/(181*mask.sum()),incomplete=(missing[mask]>0).sum(),
                            min_right=h.min(),max_right=h.max())
            confirm(table.loc[key+((sign if first else label),)],expected,key)
            agg+=1
    demand((len(detail),len(trace),len(table))==(details,points,agg),'timing rows')
    return dict(per_call=details,per_second=points,groups=agg)


def contrast(root):
    """Reduce each distinct calendar unit with integer wins and actual denominators."""
    data=pd.read_csv(root/'results/ledger.csv.gz')
    bounds=pd.read_csv(root/'results/intervals.csv')
    old=root==HERE
    if old:
        data=data[data.scope=='primary'].copy()
        data['bucket']=pd.to_datetime(data.t,unit='ms').dt.to_period('W-SUN')
        calendar=pd.period_range('2026-06-01','2026-11-30',freq='W-SUN')
        flips=pd.read_csv(root/'results/flips.csv')
    else:
        data['bucket']=pd.to_datetime(data.t,unit='ms').dt.to_period('M')
        calendar=pd.period_range('2023-12','2026-05',freq='M')
    B=len(calendar)
    looked=0
    for r in bounds.itertuples():
        sub=data[data.lag==r.lag]
        if old:
            sub=sub[sub.clock==r.clock]
        seed=27122611 if old and r.clock=='offset' else (27122610 if old else 27122613)
        draws=np.random.default_rng(seed).multinomial(B,np.full(B,1/B),20000)
        name='N' if old else r.model
        if old:
            rivals=['C'] if r.baseline=='C' else sorted(set(sub.model)-{'N'})
        else:
            rivals=MODELS[3:] if name=='P' else ['P']
        scores={}
        rates={}
        for k in [name]+rivals:
            part=sub[sub.model==k]
            cnt=part.bucket.value_counts().reindex(calendar,fill_value=0).to_numpy()
            win=part.loc[part.right==1,'bucket'].value_counts().reindex(calendar,fill_value=0).to_numpy()
            verify(len(part),cnt.sum(),'block count')
            total=np.sum(draws*cnt,axis=1)
            wins=np.sum(draws*win,axis=1)
            rates[k]=win.sum()/cnt.sum()
            scores[k]=np.divide(wins,total,where=total>0,out=np.full(len(draws),np.nan))
        delta=scores[name]-np.maximum.reduce([scores[k] for k in rivals])
        point=rates[name]-max(rates[k] for k in rivals)
        width=1/160 if old else 1/120
        keep=np.isfinite(delta)
        lo,hi=np.percentile(delta[keep],[100*width,100*(1-width)])
        verify([point,lo,hi],[r.delta,r.low,r.high],r)
        verify(sum(~keep),r.empty_draws if old else r.empty,r)
        looked+=1
    if old:
        for r in flips.itertuples():
            pick=data[(data.clock==r.clock)&(data.lag==r.lag)]
            cand=pick[pick.model=='N'].set_index('t')
            comp=pick[pick.model==r.baseline].set_index('t')
            sub=(cand.direction!=comp.direction)
            if r.to_side!='all':
                sub&=cand.direction==(1 if r.to_side=='long' else -1)
            diff=cand.right[sub]-comp.right[sub]
            verify([len(diff),sum(diff>0),sum(diff<0),sum(diff==0)],
                   [r.changed,r.saved,r.lost,r.unresolved],r)
    return dict(bounds=looked,calendar_units=B,draws_per_diff=20000,flips=len(flips) if old else 0)


def run(folder,out):
    root=folder.resolve()
    report=dict(delivery=latency(root),contrasts=contrast(root))
    out.write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
    print(report)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
