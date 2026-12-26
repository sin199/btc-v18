"""Predeclared crossing scorecard with explicit loss of previously observable time."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from market import ROOT
from prepare import TEST
from score import SPANS, MONTHS, frame, covering, describe
from cross import RULES


def intervals(z,months,weights):
    active=z[z.choice==1]
    grouped=z.groupby(['month','side'])
    n=active.groupby('month').size().reindex(months,fill_value=0)
    kept=active.groupby(['month','side']).size()
    out={}
    for item in ['right','breakout']:
        actual=active.groupby('month')[item].sum().reindex(months,fill_value=0)
        expect=(grouped[item].mean()*kept).fillna(0).groupby(level=0).sum().reindex(months,fill_value=0)
        den=weights@n.values
        diff=actual.values-expect.values
        sample=weights@diff
        lo,hi=np.quantile(sample[den>0]/den[den>0],[.0125,.9875])
        out.update({item+'_uniform':expect.sum(),item+'_delta':diff.sum()/n.sum(),
                    item+'_low':lo,item+'_high':hi})
    return out


def parts(x):
    n=len(x)
    after=x.early
    near=after&x.level_minute.between(0,4)
    far=after&(x.level_minute>=5)
    assert n==int(x.late.sum()+near.sum()+far.sum()+(after&(x.level_minute<0)).sum()+(x.whole==0).sum())
    assert (far&x.right).equals(x.breakout)
    return dict(too_soon=near.sum(),later_wrong=(far&~x.right).sum(),
                early_rate=x.breakout.mean(),direction_M=x.hit_M.sum(),
                direction_F=x.hit_F.sum(),direction_P=x.hit_P.sum(),reverse=x.hit_fade.sum())


def run(dest):
    assert __debug__
    b=pd.read_csv(ROOT/'calls.csv.gz')
    c=pd.read_csv(ROOT/'cross-calls.csv.gz')
    data=pd.read_csv(ROOT/'observed/outcomes.csv.gz',float_precision='round_trip')
    w=pd.read_csv(ROOT/'observed/waves.csv')
    assert b[['t','a']].equals(c[['t','a']])
    b=b[b.t>=TEST].copy()
    c=c[c.t>=TEST]
    b['original']=b.M_side
    b['M_side']=b.a
    b['M_source']=c.source
    for key in RULES:
        b[key]=c[key]
    samples={}
    for span,months in SPANS.items():
        k=len(months)
        ids=np.random.default_rng(261227).integers(0,k,(10000,k))
        samples[span]=np.array([np.bincount(row,minlength=k) for row in ids])
    stats,controls,cover,monthly,losses=[],[],[],[],[]
    for rule in RULES:
        windows={d:frame(b,data[data.delay==d],rule) for d in (1,2,5)}
        for d,z in windows.items():
            z['both']=windows[2].right&windows[5].right
            z['hit_M']=(z.ok==1)&((z.end-z.entry)*z.original>0)
            z['model']='M'
            if rule in ('CP','G'):
                z['source']=z['model']=rule
            common=dict(rule=rule,delay=d)
            kept=z[z.choice==1]
            for row in covering(kept,w,d):
                cover.append({**common,**row})
            for span,months in SPANS.items():
                sub=z[z.month.isin(months)]
                for side in [0,1,-1]:
                    a=sub if not side else sub[sub.side==side]
                    issued=a[a.choice==1]
                    spec=dict(**common,span=span,side=side)
                    stats.append({**spec,**describe(issued,len(months)),**parts(issued)})
                    if rule=='C':
                        controls.append(dict(**spec,n=len(issued),**intervals(a,months,samples[span])))
            if d==2:
                for month in MONTHS:
                    q=z[z.month==month]
                    x=q[q.choice==1]
                    monthly.append(dict(rule=rule,month=month,n=len(x),right=x.right.sum(),
                                        long=(x.side==1).sum(),long_right=((x.side==1)&x.right).sum(),
                                        short=(x.side==-1).sum(),short_right=((x.side==-1)&x.right).sum(),
                                        early=x.breakout.sum(),lead=x.lead.sum(),net=x.net.mean()))
                    for action in [-1,0,1]:
                        s=q[q.choice==action]
                        losses.append(dict(rule=rule,month=month,action=action,n=len(s),right=s.right.sum(),
                                           early=s.breakout.sum(),lead=s.lead.sum(),before=s.late.sum()))
    dest.mkdir(exist_ok=False)
    for name,rows in [('summary',stats),('controls',controls),('waves',cover),
                      ('monthly',monthly),('losses',losses)]:
        pd.DataFrame(rows).to_csv(dest/(name+'.csv'),index=False,float_format='%.12g')
    print(pd.DataFrame(stats).query("delay==2 and side==0 and span=='full'")[
        ['rule','n','right','monthly','accuracy','before','too_soon','early_breakout','strict_early','net']].to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
