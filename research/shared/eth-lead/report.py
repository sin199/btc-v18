"""Aggregate frozen ETH/BTC statistics, opportunity misses and paired seven-day draws."""
from screen import TEST,STOP,MIN,HOUR,ROOT
import numpy as np
import pandas as pd
from pathlib import Path
import subprocess,sys

RIVALS=['always_up','always_down','follow','reverse','btc_flow']
DAYS=(STOP-TEST)//(24*HOUR)+1
N=(DAYS+6)//7


def summarize(z):
    return dict(n=len(z),correct=int(z.right.sum()),accuracy=z.right.mean(),
                unavailable=int(z.delta.isna().sum()),flat=int(z.delta.eq(0).sum()),
                **{k:int(z[k].sum()) for k in RIVALS},
                gross=z.gross.mean(),net=z.net.mean(),stress=z.stress.mean(),
                net_count=int(z.net.count()),paid=int((z.fund.fillna(0)!=0).sum()),
                flagged=int(z.flagged.sum()))


def interval(z,draws):
    week=(z.t-TEST)//(7*24*HOUR)
    counts=np.array([np.bincount(week,weights=v,minlength=N) for v in
                     [np.ones(len(z)),z.right,*[z[k] for k in RIVALS]]])
    sums=counts@draws.T
    assert np.all(sums[0]>0)
    q=sums[1]/sums[0]
    gap=q-sums[2:].max(0)/sums[0]
    lo,hi=np.quantile(q,[.025,.975])
    diff_lo,diff_hi=np.quantile(gap,[.025,.975])
    return dict(n=len(z),accuracy=z.right.mean(),low=lo,high=hi,
                best=z[RIVALS].sum().idxmax(),delta=z.right.mean()-z[RIVALS].mean().max(),
                delta_low=diff_lo,delta_high=diff_hi)


def lead_report(z,method):
    rows=[]
    for sign in [0,1,-1]:
        possible=z[z.opportunity.eq(1)]
        if sign:
            possible=possible[possible['first']==sign]
        used=possible[possible[method]==1]
        calls=z[z[method]==1]
        if sign:
            calls=calls[calls.side==sign]
        count=int(used.strict.sum())
        assert count==calls.strict.sum()
        rows.append(dict(move=sign,all_opportunities=len(possible),caught=count,
                         opposite=len(used)-count,missed=len(possible)-len(used),alerts=len(calls),
                         late=int(calls.late.sum()),ambiguous=int(calls['first'].eq(2).sum()),
                         no_touch=int(calls['first'].eq(0).sum()),unknown=int(calls['first'].eq(3).sum()),
                         correct_at_30_and_early=int((calls.strict*calls.right30).sum()),
                         median_lead=calls.loc[calls.strict==1,'lead'].median()))
    return rows


def run(out):
    subprocess.run(['sha256sum','--quiet','-c','LEDGER.sha256'],cwd=ROOT,check=True)
    x=pd.read_csv(ROOT/'results/ledger.csv.gz')
    stamps=pd.to_datetime(x.t,unit='ms',utc=True)
    x['month']=stamps.dt.strftime('%Y-%m')
    x['segment']=stamps.dt.year-(stamps.dt.month<12).astype(int)
    rng=np.random.default_rng(261226)
    draws=np.stack([np.bincount(row,minlength=N) for row in rng.integers(0,N,(10000,N))])
    results,monthly,paired,leads,losses=[],[],[],[],[]
    for d,y in x.groupby('delay'):
        for method in ['alert','raw_alert']:
            key=dict(delay=d,method=method)
            slots=y[y[method]==1]
            assert slots.t.is_unique and slots.t.diff().dropna().min()>=HOUR
            leads.extend([{**key,**r} for r in lead_report(y,method)])
            for h in (15,30,60):
                z=slots.copy()
                for k in ['right','gross','fund','net','stress']:
                    z[k]=z[k+str(h)]
                z['delta']=z['exit'+str(h)]-z.entry
                for k,v in zip(RIVALS,[1,-1,z.btc,-z.btc,z.flow]):
                    z[k]=(z.delta*v>0).astype(int)
                base=dict(**key,h=h)
                for side in (0,1,-1):
                    f=z if not side else z[z.side==side]
                    g=y[y.candidate==1]
                    if side:
                        g=g[g.side==side]
                    spec=dict(**base,side=side)
                    losses.append(dict(**spec,candidates=len(g),selected=len(f),correct=int(f.right.sum()),
                                       skipped=len(g)-len(f),skipped_correct=int(g[f'right{h}'].sum()-f.right.sum())))
                    for period,a in [('all',f),('unflagged',f[f.flagged==0]),*f.groupby('segment')]:
                        results.append(dict(**spec,period=period,**summarize(a)))
                    if h==30:
                        paired.append(dict(**spec,**interval(f,draws)))
                if h==30:
                    for m in pd.period_range('2023-12','2026-11',freq='M'):
                        f=z[z.month==str(m)]
                        monthly.append(dict(**base,month=str(m),full=int(str(m)!='2023-12'),
                                            long_n=int((f.side==1).sum()),short_n=int((f.side==-1).sum()),
                                            early=int(f.strict.sum()),**summarize(f)))
    out.mkdir(exist_ok=False)
    for name,rows in [('summary',results),('calendar',monthly),('intervals',paired),('lead',leads),('skipped',losses)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'),index=False)
    a=pd.DataFrame(paired)
    p=a[(a.method=='alert')&(a.delay==1)].set_index('side')
    q=a[(a.method=='alert')&(a.delay==5)&(a.side==0)].iloc[0]
    tests={'at_least_720':p.loc[0,'n']>=720,'both_at_least_100':min(p.n)>=100,
           'all_at_least_70pct':min(p.accuracy)>=.7,'over_best_low_positive':p.loc[0,'delta_low']>0,
           'over_best_after_5m':q.delta>0}
    pd.DataFrame(tests.items(),columns=['test','passed']).to_csv(out/'checks.csv',index=False)
    print('Calendar days / weeks:',DAYS,N)


if __name__=='__main__':
    run(Path(sys.argv[1]))
