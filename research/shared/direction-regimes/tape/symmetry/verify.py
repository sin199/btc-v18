"""Re-evaluate positive and negated inputs separately, then check every reported contrast."""
from bisect import bisect_right
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from tape.check import check_call, equal
from tape.rebuild import TEST0, ROOT

MAIN=ROOT/'tape'
NAMES=['G','C','F','C0','F0']


def verify_directions(locked):
    q=pd.read_csv(locked/'directions.csv').set_index('t')
    p=pd.read_csv(MAIN/'locked/calls.csv').set_index('t')
    f=pd.read_csv(MAIN/'locked/inputs.csv').set_index('t').loc[p.index]
    params=json.loads((MAIN/'locked/weights.json').read_text())
    parts=json.loads((locked/'terms.json').read_text())
    diff={}
    assert q.index.equals(p.index) and f.ready.eq(1).all()
    np.testing.assert_array_equal(q[['G','C','F']],np.sign(p[['G','C','F']]))
    for key,m in [('C',4),('F',6)]:
        w=params[key]
        slopes=np.array(w['coef'])
        def value(data):
            transformed=(data-np.array(w['mean']))/np.array(w['sd'])
            linear=(slopes[:,1:]@transformed+slopes[:,0])
            return linear[0]-linear[1]
        z=value(np.zeros(m))
        assert abs(z-parts[key]['offset'])<1e-11
        err=0.
        for r in f.itertuples():
            a=np.array([r.G/1e8,np.sign(r.G),1e4*(r.close90/r.previous-1),
                       1e4*(r.close90/r.close60-1),
                       2*r.buy60/(r.buy60+r.sell60)-1,
                       2*r.buy30/(r.buy30+r.sell30)-1])[:m]
            g=value(a)
            opposite=value(-a)
            assert np.sign(g)==q.at[r.Index,key]
            assert np.sign(g-opposite)==q.at[r.Index,key+'0']
            err=max(err,abs(.5*(g-opposite)-q.at[r.Index,key+'_odd']))
        assert err<1e-10
        diff[key]=float(err)
    return q,diff


def verify(locked,results,target):
    q,err=verify_directions(locked)
    o=pd.read_csv(MAIN/'results/quotes.csv.gz',float_precision='round_trip').set_index(['t','lag'])
    waves=pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    waves=waves[waves.touch>=TEST0]
    clock=list(q.index)
    summaries,monthly,recall=[],[],[]
    right={}
    for d in (150,330):
        prices=o.xs(d,level='lag').loc[q.index].to_dict('index')
        for key in NAMES:
            a=pd.DataFrame([check_call(prices[t],sign) for t,sign in q[key].items()],index=q.index)
            right[d,key]=a.right
            for label,side in [('all',0),('short',-1),('long',1)]:
                subset=a[q[key]==side] if side else a
                stats={col:(subset[col].mean() if col.endswith('_bp') else subset[col].sum()) for col in a}
                summaries.append(dict(key=key,lag=d,side=label,n=len(subset),rate=subset.right.mean(),**stats))
            a['month']=pd.to_datetime(a.index,unit='ms',utc=True).strftime('%Y-%m')
            a['direction']=q[key]
            for month,group in a.groupby('month'):
                monthly.append(dict(key=key,lag=d,month=month,n=len(group),right=group.right.sum(),
                    long=(group.direction==1).sum(),short=(group.direction==-1).sum(),
                    early=group.early.sum(),net_bp=group.net_bp.mean()))
            for offset in (0,59):
                counts={s:[0,0,0] for s in (-1,1)}
                for r in waves.itertuples():
                    j=bisect_right(clock,r.touch+(offset-d-300)*1000)-1
                    hit=0
                    if j>=0 and r.touch+(offset-d)*1000-clock[j]<=1800000:
                        hit=q.at[clock[j],key]*r.side
                    counts[r.side][int(hit)+1]+=1
                counts[0]=[sum(i) for i in zip(counts[1],counts[-1])]
                for label,side in [('all',0),('long',1),('short',-1)]:
                    neg,no,pos=counts[side]
                    recall.append(dict(key=key,lag=d,market=label,shift=offset,n=pos+neg+no,
                                       aligned=pos,opposite=neg,miss=no))
    equal(pd.read_csv(results/'summary.csv'),pd.DataFrame(summaries),['key','lag','side'])
    equal(pd.read_csv(results/'monthly.csv'),pd.DataFrame(monthly),['key','lag','month'])
    equal(pd.read_csv(results/'recall.csv'),pd.DataFrame(recall),['key','lag','shift','market'])
    changes=pd.read_csv(results/'changes.csv')
    assert len(changes)==48 and not changes.duplicated(['old','new','lag','switch']).any()
    for r in changes.itertuples():
        a=q[r.old]
        b=q[r.new]
        take=(a!=b)
        if r.switch!='all':
            take&=(a==(-1 if r.switch=='short_to_long' else 1))
        change=(right[r.lag,r.new]-right[r.lag,r.old])[take]
        assert (len(change),sum(change==1),sum(change==-1),sum(change==0),sum(change))==(
            r.n,r.rescued,r.lost,r.neither,r.delta)
    intervals=pd.read_csv(results/'intervals.csv')
    assert len(intervals)==16 and intervals.main.sum()==2
    month=pd.to_datetime(q.index,unit='ms',utc=True).strftime('%Y-%m')
    pick=np.random.Generator(np.random.PCG64(26122605)).choice(24,(10000,24))
    for r in intervals.itertuples():
        effect=right[r.lag,r.new]-right[r.lag,r.old]
        totals=effect.groupby(month).agg(['count','sum'])
        dist=totals['sum'].to_numpy()[pick].sum(axis=1)/totals['count'].to_numpy()[pick].sum(axis=1)
        np.testing.assert_allclose([r.difference,r.low,r.high],
                      [effect.mean(),*np.percentile(dist,[1.25,98.75])],atol=1e-10)
    report=dict(max_odd_error=err,directions=len(q)*2,changed_sign_errors=0,
                summaries=len(summaries),months=len(monthly),recall=len(recall),
                changes=len(changes),intervals=len(intervals))
    print(report)
    with target.open('x') as f:
        json.dump(report,f,indent=2,sort_keys=True)
        f.write('\n')


if __name__=='__main__':
    assert __debug__
    verify(*map(Path,sys.argv[1:]))
