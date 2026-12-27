"""Rebuild the accounting, intervals, paths and event-time matches without score.py."""
from bisect import bisect_left
from pathlib import Path
import sys
import json
import numpy as np
import pandas as pd
from first_move.verify_counts import compare
from premium.files import check,require_files,dump
from .gate import ROOT,verify

TERMS=('right flat missing both_end same opposite none tie no_entry both_first early activity launch up_launch '
       'down_launch early_both wrong_launch priced positive flag').split()
RULES='long short move15 reverse15 move1 reverse1'.split()
ALL='WAVUBH'
SOURCE=ROOT.parent/'premium'


def read(name):
    return pd.read_csv(ROOT/'results'/name)


def ratio(x,d):
    return x/d if d else np.nan


def counts(g):
    n=len(g)
    info=dict(n=n)
    for k in TERMS:
        info[k]=int(g[k].sum())
    for k in ('gross_bp','funding_bp','net_bp','stress_bp'):
        info[k]=ratio(sum(g[k]),n)
    info.update({'base_'+k:int(g[k].sum()) for k in RULES})
    info['right_lo']=int(g.loc[~g.flag,'right'].sum())
    info['right_hi']=n-int((~g.flag&~g.right).sum())
    for k in 'right activity same early launch early_both'.split():
        info[k+'_rate']=ratio(info[k],n)
    info['direction_if_launch']=ratio(info['early_both'],info['launch'])
    check(info['launch']==info['wrong_launch']+info['early_both']==info['up_launch']+info['down_launch'],
          'partitions')
    return info


def strata(a):
    parts,calendar,groups=[],[],[]
    day=pd.period_range('2023-12','2026-11',freq='M').astype(str)
    for (window,lag),pool in a.groupby(['window','lag']):
        for m in ALL:
            key=dict(window=window,lag=lag,method=m)
            state=pool[m+'_state']
            sel=pool.loc[state=='send']
            for name in ['short','all','long']:
                q=sel if name=='all' else sel.loc[(sel.direction==1)==(name=='long')]
                groups.append(dict(**key,side=name,**counts(q)))
            available=day[:30] if window=='primary' else day[30:]
            for month in available:
                q=sel[sel.month==month]
                info=counts(q)
                for d,name in [(1,'long'),(-1,'short')]:
                    info[name+'_n']=int((q.direction==d).sum())
                    info[name+'_right']=int(((q.direction==d)&q.right).sum())
                calendar.append(dict(**key,month=month,**info))
            alloc=0
            for p in ('P','H'):
                for kind in ['reject','send','cooldown']:
                    for u in ['send','cooldown']:
                        z=pool.loc[(pool.panel==p)&(state==kind)&(pool.U_state==u)]
                        if len(z):
                            parts.append(dict(**key,source=p,decision=kind,unfiltered=u,**counts(z)))
                            alloc+=len(z)
            check(alloc==len(pool),'includes every candidate')
    by=['window','method','lag']
    return dict(summary=compare(read('summary.csv'),groups,by+['side']),
                monthly=compare(read('monthly.csv.gz'),calendar,by+['month']),
                flow=compare(read('flow.csv'),parts,by+['source','decision','unfiltered']))


def waves(a):
    independent=pd.read_csv(SOURCE/'market/waves.csv.gz')
    result=[]
    for (w,d),p in a.groupby(['window','lag']):
        events=independent.loc[independent.window==w]
        for m in ALL:
            q=p.loc[p[m+'_state']=='send'].sort_values('t')
            arrivals=(q.t+1000*d).to_list()
            side=q.direction.to_list()
            for offset in [0,59]:
                def probe(t):
                    j=bisect_left(arrivals,t-1800000)
                    if j<len(arrivals) and arrivals[j]<=t-300000:
                        return side[j]
                    return 0
                response=np.array([probe(x+1000*offset) for x in events.touch])
                truth=events.side.to_numpy()
                for name,s in [('all',0),('short',-1),('long',1)]:
                    z=(truth*response)[truth==s if s else truth!=0]
                    result.append(dict(window=w,method=m,lag=d,edge=offset,side=name,waves=len(z),
                        hits=(z>0).sum(),wrong=(z<0).sum(),miss=(z==0).sum(),share=np.mean(z>0)))
    return compare(read('recall.csv'),result,['window','lag','method','edge','side'])


def curve(a):
    # Price grid is independent of alert selection. Aggregate by second first, then by row.
    p=pd.read_csv(SOURCE/'arrival/grid.csv.gz')
    p=p[p.t.isin(a.t)].copy()
    check((p.entry>0).all() and (p.end>0).all(),'complete prices here')
    p['target']=(p.end>p.entry).astype(int)-(p.end<p.entry).astype(int)
    q=p.pivot(index='t',columns='lag',values='target')
    check(q.notna().all().all() and q.columns.to_list()==list(range(180,361)),'full grid')
    items=[]
    for w,u in a[a.lag==180].groupby('window'):
        for m in ALL:
            chosen=u[u[m+'_state']=='send'].set_index('t')
            y=q.loc[chosen.index]
            hits=y.eq(chosen.direction,axis=0)
            perfect=(y.abs().sum(axis=1)==181)&y.nunique(axis=1).eq(1)
            fixed=hits.all(axis=1).sum()
            known=hits.loc[~chosen.flag].sum()
            invalid=chosen.flag.sum()
            for sec,total in hits.sum().items():
                items.append(dict(window=w,method=m,n=len(y),lag=sec,right=total,low=known[sec],
                                  high=known[sec]+invalid,robust=fixed,oracle=perfect.sum()))
    return compare(read('seconds.csv.gz'),items,['window','method','lag'])


def intervals(a):
    rng=np.random.default_rng(27122616)
    weights=np.array([np.bincount(rng.choice(30,size=30),minlength=30) for _ in range(20000)])
    weights=np.vstack([np.ones(30,dtype=np.int64),weights])
    points=[]
    for d in [180,360]:
        x=a[(a.lag==d)&(a.window=='primary')]
        ix=pd.period_range('2023-12','2026-05',freq='M').astype(str)
        def freq(method,field):
            group=x.loc[x[method+'_state']=='send'].groupby('month')
            num=(group[field].sum().reindex(ix,fill_value=0)).values
            den=group.size().reindex(ix,fill_value=0).values
            return (weights@num)/(weights@den)
        for name in (['U','A','H','simple'] if d==180 else ['H','simple']):
            metric='early_both' if name in ('A','U') else 'right'
            actual=freq('W',metric)
            if name=='simple':
                candidates=np.array([freq('W',rule) for rule in RULES])
                goal=candidates.max(axis=0)
                best='base_'+RULES[candidates[:,0].argmax()]
            else:
                goal=freq(name,metric)
                best=metric
            xobs=actual-goal
            lo,hi=pd.Series(xobs[1:]).quantile([.00625,.99375])
            points.append(dict(lag=d,metric=metric,against=name,best=best,rate=actual[0],reference=goal[0],
                               delta=xobs[0],low=lo,high=hi,draws=len(weights)-1,level=.9875))
    verdict=json.loads((ROOT/'results/decision.json').read_text())
    targets=read('summary.csv').query("window=='primary' and method=='W'")
    truth=dict(count=all(r.n>=(600 if r.side=='all' else 100) for r in targets.itertuples()),
               direction=all(r.right*10>=7*r.n for r in targets.itertuples()),
               four_lower_bounds=all(r['low']>0 for r in points if r['lag']==180),
               slower_advantage=all(r['delta']>0 for r in points if r['lag']==360))
    truth['passed']=all(truth.values())
    check(truth==verdict,'decision')
    return compare(read('pairs.csv'),points,['lag','against'])


def run(out):
    verify('MODEL','LOCK','RESULTS')
    require_files('ARRIVAL_GRID','MARKET')
    a=read('events.csv.gz')
    info=dict(**strata(a),wave_rows=waves(a),receipt_seconds=curve(a),paired=intervals(a))
    dump(info,out)
    print(info)


if __name__=='__main__':
    run(Path(sys.argv[1]))
