"""FA03 historical public print accuracy, arrival effects, costs, symmetry and coverage."""
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd

from anchor import CUT,DAY
from market import MIN,ROOT,STOP
from report import coverage,lead,score,stats

METHODS=('X','I','FA01','S','F','P')
BENCH=['up','down','fade','push','P','F','S']


def tests(x, weights):
    w=(x.t.to_numpy()-CUT)//(7*DAY)
    den=np.bincount(w,minlength=weights.shape[1])@weights.T
    n=np.bincount(w,weights=x.hit,minlength=weights.shape[1])@weights.T
    m=den>0
    lo,hi=np.quantile(n[m]/den[m],[.025,.975])
    return dict(low=lo,high=hi,draws=int(m.sum()))


def summarize(x):
    gross=x.side*x.gross
    net=gross-x.side*x.fund
    fee=1+x.exit/x.entry
    return dict(n=len(x),right=int(x.hit.sum()),accuracy=x.hit.mean(),unknown=int(x.entry.isna().sum()+
                (x.entry.notna()&x.exit.isna()).sum()),flat=(x.exit==x.entry).sum(),
                gross=gross.mean(),net=(net-7*fee).mean(),stress=(net-15*fee).mean(),
                net_n=int((net-7*fee).count()),funding_events=int(x.paid.sum()),
                **{k:int(x[k+'_hit'].sum()) for k in BENCH})


def parted(z):
    yield 0,z
    for s in [1,-1]:
        yield s,z[z.side==s]


def grids():
    f=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    extra=pd.read_csv(ROOT/'outside.csv')
    x=f[f.t>=CUT].reset_index(drop=True)
    assert np.array_equal(x.t,extra.t)
    assert np.array_equal(-x.s,extra.side)
    for m in ['X','I']:
        x[m]=extra[m]
        x[m+'_side']=extra.side
        x[m+'_ok']=extra[m+'_ok']
    x['month']=pd.to_datetime(x.t,unit='ms').dt.strftime('%Y-%m')
    return x


def build():
    g=grids()
    price=pd.read_csv(ROOT/'valuation/prices.csv.gz')
    events=pd.read_csv(ROOT/'valuation/waves.csv')
    outcome=pd.read_csv(ROOT/'arrival/arrival.csv.gz')
    events=events[(events.anchor>=CUT)&(events.touch<STOP)]
    ref=price[price.delay==1][['t','dir30']].rename(columns={'dir30':'minute_sign'})
    q=outcome.merge(g,on='t',validate='many_to_one').merge(ref,on='t',validate='many_to_one')
    assert len(q)==2*len(g)
    n=(STOP-CUT+7*DAY-1)//(7*DAY)
    rng=np.random.default_rng(261231)
    weights=np.array([np.bincount(row,minlength=n) for row in rng.integers(0,n,(10000,n))])
    summary,monthly,counts,lead_rows,wave_rows,methods=[],[],[],[],[],[]
    for label in METHODS:
        selected=q[q[label]==1].copy()
        side=selected[label+'_side']
        y=selected.sign
        choices=[1,-1,-selected.s,selected.s,selected.P_side,selected.F_side,selected.S_side]
        for key,v in zip(BENCH,choices):
            selected[key+'_hit']=(v*y>0).astype(int)
        selected['side']=side
        selected['hit']=(y*side>0).astype(int)
        selected['old']=(selected.minute_sign*side>0).astype(int)
        for d in [15,89]:
            at=selected[selected.delay==d]
            for s,z in parted(at):
                base=dict(rule=label,delay_sec=d,side=s)
                summary.append(dict(**base,**summarize(z),**tests(z,weights),
                                    minute_hits=z.old.sum(),gained=((z.hit==1)&(z.old==0)).sum(),
                                    lost=((z.hit==0)&(z.old==1)).sum(),
                                    price_side_changed=(z.sign!=z.minute_sign).sum(),
                                    vs_fade_disagree=(z.side!=-z.s).sum()))
            for month in sorted(g.month.unique()):
                a=at[at.month==month]
                monthly.append(dict(rule=label,delay_sec=d,month=month,long_n=(a.side==1).sum(),
                                    long_right=a.loc[a.side==1,'hit'].sum(),short_n=(a.side==-1).sum(),
                                    short_right=a.loc[a.side==-1,'hit'].sum(),**summarize(a)))
        for d in [1,5]:
            z=g.merge(price[price.delay==d],on='t',validate='one_to_one')
            z=score(z.assign(side=z[label+'_side']),30)
            yes=z[z[label]==1]
            for s,a in parted(yes):
                lead_rows.append(dict(rule=label,delay_min=d,side=s,**lead(a),
                                      right=a.won.sum(),net=a.net.mean()))
            for r in coverage(yes,events,d):
                wave_rows.append(dict(rule=label,delay_min=d,**r))
            if label not in ('X','I'):
                continue
            for k,sel in [('eligible',z[label+'_ok']==1),('sent',z[label]==1),
                          ('cooldown',z[label].eq(0)&z[label+'_ok'].eq(1)),('filtered',z[label+'_ok']==0)]:
                counts.append(dict(rule=label,delay_min=d,group=k,**stats(z[sel])))
    main=pd.DataFrame(summary)
    for name in METHODS:
        a=main[main.rule==name]
        methods.append(dict(rule=name,calls=a.n.max(),annual=a.n.max()>=240,sides=a.n.min()>=100,
                            both_delays=(a.accuracy>=.7).all(),min_accuracy=a.accuracy.min()))
    return dict(summary=main,calendar=pd.DataFrame(monthly),stages=pd.DataFrame(counts),
                lead=pd.DataFrame(lead_rows),waves=pd.DataFrame(wave_rows),criteria=pd.DataFrame(methods))


if __name__=='__main__':
    assert __debug__
    for name in ('OUTSIDE','DELIVERY','PATHS'):
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=ROOT,check=True)
    out=Path(sys.argv[1])
    tables=build()
    out.mkdir(exist_ok=False)
    for name,x in tables.items():
        x.to_csv(out/(name+'.csv'),index=False)
    print(tables['summary'].query('side==0')[['rule','delay_sec','n','right','accuracy','unknown','net','fade']])
