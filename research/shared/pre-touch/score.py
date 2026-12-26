"""Summarize every locked approach, no new selection from observed outcomes."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from forecast import RULES
from market import ROOT, MIN
from prepare import TEST

MONTHS=list(map(str,pd.period_range('2023-12','2026-11',freq='M')))
SPANS={'full':MONTHS,**{'year'+str(i+1):MONTHS[12*i:12*(i+1)] for i in range(3)}}
BENCH=['P','F','fade','follow','up','down']


def ratio(num,n):
    return num/n if n else np.nan


def frame(book,q,rule):
    key=rule if rule in ('P','F','M30') else 'M'
    z=book.merge(q,on='t',how='inner',validate='one_to_one')
    assert len(z)==len(book)
    z['month']=pd.to_datetime(z.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    z['choice']=z[rule]
    z['source']=z[key+'_source']
    z['side']=z[key+'_side']
    d=z.end-z.entry
    z['right']=(z.ok==1)&(d*z.side>0)
    z['opposite']=(z.ok==1)&(d*z.side<0)
    z['early']=(z.whole==1)&(z.touched_before==0)
    z['lead']=z.early&(z.moved_before==0)&(z.first_minute>=5)&(z.first_side==z.side)&z.right
    z['breakout']=z.early&(z.level_minute>=5)&(z.a==z.side)&z.right
    z['late']=(z.touched_before==1)&(z.whole==1)
    z['opportunity']=z.early&(z.moved_before==0)&(z.first_minute>=5)&(z.first_side!=0)
    z['gross']=(d*z.side*1e4/z.entry).where(z.ok==1)
    z['net']=z.gross-z.side*z.fund_bp-7*(1+z.end/z.entry.where(z.entry>0))
    z['stress']=z.net-8*(1+z.end/z.entry.where(z.entry>0))
    for label,s in [('P',z.P_side),('F',z.F_side),('fade',-z.a),('follow',z.a),('up',1),('down',-1)]:
        z['hit_'+label]=(z.ok==1)&(d*s>0)
    return z


def describe(z,months):
    n=len(z)
    return dict(n=n,monthly=n/months,right=z.right.sum(),accuracy=ratio(z.right.sum(),n),
                both_2_5=z.both.sum(),opposite=z.opposite.sum(),missing=(z.ok==0).sum(),
                flat=((z.ok==1)&(z.end==z.entry)).sum(),known_accuracy=ratio(z.right.sum(),z.ok.sum()),
                degraded=(z.source!=z.model).sum(),before=z.late.sum(),path_missing=(z.whole==0).sum(),
                hit_after=(z.early&(z.level_minute>=0)).sum(),
                never=(z.early&(z.level_minute<0)).sum(),early_breakout=z.breakout.sum(),
                first_opportunity=z.opportunity.sum(),strict_early=z.lead.sum(),
                strict_rate=ratio(z.lead.sum(),n),net_n=z.net.count(),settlements=z.settlement.sum(),
                gross=z.gross.mean(),net=z.net.mean(),stress=z.stress.mean())


def month_comparison(z,months,draws):
    active=z[z.choice==1]
    x=active.groupby('month')[['right']+['hit_'+k for k in BENCH]].sum().reindex(months,fill_value=0)
    n=active.groupby('month').size().reindex(months,fill_value=0)
    universe=z.groupby(['month','side']).right.mean()
    retained=active.groupby(['month','side']).size()
    expect=(universe*retained).fillna(0).groupby(level=0).sum().reindex(months,fill_value=0)
    fill=np.column_stack([n,x,expect])
    total=fill.sum(0)
    assert total[0]==len(active)
    other=total[2:-1]
    k=int(np.argmax(other))
    a=draws@fill
    a=a[a[:,0]>0]
    def comparison(delta):
        return np.quantile(delta,[.0125,.9875]) if len(delta) else (np.nan,np.nan)
    lo,hi=comparison((a[:,1]-a[:,2:-1].max(axis=1))/a[:,0])
    l2,h2=comparison((a[:,1]-a[:,-1])/a[:,0])
    return dict(n=int(total[0]),right=int(total[1]),**{b:int(v) for b,v in zip(BENCH,other)},
                strongest=BENCH[k],vs_strong=ratio(total[1]-other[k],total[0]),low=lo,high=hi,
                uniform=total[-1],vs_uniform=ratio(total[1]-total[-1],total[0]),low2=l2,high2=h2,
                draws=len(a),flip_F=(active.side!=active.F_side).sum(),
                rescued_F=(active.right&~active.hit_F).sum(),lost_F=(~active.right&active.hit_F).sum())


def covering(z,waves,delay):
    arrival=z.t.to_numpy()+delay*MIN
    assert np.all(np.diff(arrival)>=60*MIN)
    w=waves.touch.to_numpy()
    j=np.searchsorted(arrival,w-5*MIN,side='right')-1
    allowed=(j>=0)&(arrival[j]>=w-30*MIN)
    side=z.side.to_numpy()[j]
    for a in (0,1,-1):
        keep=np.ones(len(w),bool) if not a else (waves.side.values==a)
        yield dict(side=a,n=int(keep.sum()),same=int((allowed&keep&(side==waves.side)).sum()),
                   reverse=int((allowed&keep&(side!=waves.side)).sum()),miss=int((keep&~allowed).sum()))


def tables(book,outcomes,waves,out):
    out.mkdir(exist_ok=False)
    rows,controls,excluded,cover,calendar,sources=[],[],[],[],[],[]
    draws={}
    for label,months in SPANS.items():
        num=len(months)
        ids=np.random.default_rng(261226).integers(0,num,(10000,num))
        draws[label]=np.array([np.bincount(row,minlength=num) for row in ids])
    for rule in RULES:
        panels={d:frame(book,outcomes[outcomes.delay==d],rule) for d in (1,2,5)}
        assert panels[2].t.equals(panels[5].t)
        for d,z in panels.items():
            z['both']=panels[2].right&panels[5].right
            z['model']=rule if rule in ['P','F','M30'] else 'M'
            selected=z[z.choice==1]
            tags=dict(rule=rule,delay=d)
            for r in covering(selected,waves,d):
                cover.append({**tags,**r})
            for label,months in SPANS.items():
                piece=z[z.month.isin(months)]
                for side in (0,1,-1):
                    a=piece if not side else piece[piece.side==side]
                    spec=dict(**tags,span=label,side=side)
                    rows.append({**spec,**describe(a[a.choice==1],len(months))})
                    if rule=='M':
                        controls.append({**spec,**month_comparison(a,months,draws[label])})
            if d!=2:
                continue
            for side in (0,1,-1):
                a=z if not side else z[z.side==side]
                for status,group in a.groupby('choice'):
                    excluded.append(dict(**tags,side=side,status=status,**describe(group,36)))
            for month in MONTHS:
                a=selected[selected.month==month]
                calendar.append(dict(rule=rule,month=month,n=len(a),right=a.right.sum(),
                                     long=(a.side==1).sum(),long_right=((a.side==1)&a.right).sum(),
                                     short=(a.side==-1).sum(),short_right=((a.side==-1)&a.right).sum(),
                                     before=a.late.sum(),strict_early=a.lead.sum(),net=a.net.mean()))
            for name,sub in selected.groupby('source'):
                sources.append(dict(rule=rule,source=name,**describe(sub,36)))
    for name,items in [('summary',rows),('controls',controls),('excluded',excluded),
                       ('waves',cover),('monthly',calendar),('sources',sources)]:
        pd.DataFrame(items).to_csv(out/(name+'.csv'),index=False,float_format='%.12g')
    print(pd.DataFrame(rows).query("delay==2 and span=='full' and side==0")[
        ['rule','n','right','accuracy','monthly','before','early_breakout','strict_early','net']].to_string(index=False))


if __name__=='__main__':
    assert __debug__
    frozen=pd.read_csv(ROOT/'calls.csv.gz')
    tables(frozen[frozen.t>=TEST],pd.read_csv(ROOT/'observed/outcomes.csv.gz',float_precision='round_trip'),
           pd.read_csv(ROOT/'observed/waves.csv'),Path(sys.argv[1]))
