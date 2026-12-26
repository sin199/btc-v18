"""FA05 scoring. All clock changes move the entry and the endpoint together."""
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd

from events import ZIP
from market import MIN, START, ROOT, read, utc
from price import first, touch
from report import coverage

CUT=utc('2025-12-01')
CLOCKS=[120,300,89]
SIDES=[0,1,-1]


def grade_minutes(g,seconds,bars,marks,fees):
    d=seconds//60
    t=g.t.to_numpy()
    k=(t-START)//MIN
    a=k+d
    b=a+30
    px,hi,lo,close=np.rint(bars[:,1:5]*100).astype(np.int64).T
    ok=bars[:,5]>0
    pre=k[:,None]+np.arange(d)
    ready=ok[pre].all(axis=1)
    up,dn=touch(close[k-1,None],hi[pre],lo[pre])
    late=ready&(up|dn).any(axis=1)
    direction,lag=first(a,px,hi,lo,ok)
    direction[~ready]=3
    opportunity=(abs(direction)==1)&(lag>=5)&~late
    x=np.where(ok[a],px[a]/100,np.nan)
    y=np.where(ok[b],px[b]/100,np.nan)
    begin=np.searchsorted(fees[:,0],bars[a,0],side='right')
    end=np.searchsorted(fees[:,0],bars[b,0],side='right')
    cash=np.zeros(len(t))
    paid=(end>begin)
    assert np.all(end-begin<=1)
    f=begin[paid]
    cash[paid]=fees[f,1]*marks[480*f-1,1]
    return g.assign(clock=seconds,entry=x,exit=y,fund=1.e4*cash/x,paid=paid.astype(int),
                    late=late.astype(int),first=direction,lead=lag,opportunity=opportunity.astype(int))


def grade_ticks(g):
    q=pd.read_csv(ROOT/'raw_result/arrival.csv.gz')
    rows=q[q.delay==89][['t','entry','exit','fund','paid']]
    z=g[g.t>=CUT].merge(rows,on='t',validate='one_to_one')
    assert len(z)==(g.t>=CUT).sum()
    return z.assign(clock=89)


def data(cache):
    for key in ['RECEIVED-LOCK','LOCK','RAW-RESULTS','PATHS','INPUTS']:
        subprocess.run(['sha256sum','-c','--quiet',key+'.sha256'],cwd=ROOT,check=True)
    g=pd.read_csv(ROOT/'received.csv')
    f=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    assert (g.t+60_000==g.decided).all()
    assert np.array_equal(g.t,f.loc[f.S==1,'t']) and np.array_equal(g.side,f.loc[f.S==1,'S_side'])
    g=g.merge(f[['t','s','F_side']],on='t',validate='one_to_one')
    g['month']=pd.to_datetime(g.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    g['period']=g.month.str[:4].astype(int)+g.month.str[5:].eq('12').astype(int)
    series=[read(cache,name) for name in ['perp','mark','fee']]
    z=pd.concat([grade_minutes(g,d,*series) for d in CLOCKS[:2]]+[grade_ticks(g)],ignore_index=True)
    assert ((z.t+1000*z.clock)>z.decided).all() and not z.duplicated(['clock','t']).any()
    x,y=z.entry,z.exit
    z['right']=(y-x)*z.side>0
    z['fade']=(y-x)*z.s<0
    z['F']=(y-x)*z.F_side>0
    z['up']=y>x
    z['down']=y<x
    z['five']=((y*100).round()-(x*100).round())*z.side*2000>=(x*100).round()
    z['gross_bp']=z.side*(y-x)*1.e4/x
    for key,fee in [('net_bp',7),('stress_bp',15)]:
        z[key]=z.gross_bp-z.fund*z.side-fee*(x+y)/x
    z['early']=z.opportunity.eq(1)&z['first'].eq(z.side)
    z['wrong_first']=z.opportunity.eq(1)&z['first'].eq(-z.side)
    z.loc[z.clock==89,['early','wrong_first']]=False
    return z


def parts(z):
    return [('original',z),('kept',z[z.keep==1]),('skipped',z[z.keep==0]),
            ('inside',z[z.state=='inside']),('against',z[z.state=='against']),
            ('ahead',z[z.state=='ahead']),('missing',z[z.state=='missing'])]


def info(a,nmonths,clock):
    return dict(n=len(a),monthly=len(a)/nmonths,right=a.right.sum(),accuracy=a.right.mean(),
                fade=a.fade.sum(),long_correct=a.up.sum(),short_correct=a.down.sum(),F=a.F.sum(),
                five=a.five.sum(),unknown=(a.entry.isna()|a.exit.isna()).sum(),flat=a.exit.eq(a.entry).sum(),
                priced=a.net_bp.count(),fund_events=a.paid.sum(),gross=a.gross_bp.mean(),
                net=a.net_bp.mean(),stress=a.stress_bp.mean(),
                early=a.early.sum() if clock!=89 else np.nan,late=a.late.sum() if clock!=89 else np.nan,
                early_right=(a.early&a.right).sum() if clock!=89 else np.nan,
                opposite_first=a.wrong_first.sum() if clock!=89 else np.nan)


def compare(g,clock,months):
    rows=[]
    for month in months:
        for side in (1,-1):
            a=g[(g.month==month)&(g.side==side)]
            posts=a[a.keep==1]
            rows.append(dict(clock=clock,month=month,side=side,n=len(a),correct=a.right.sum(),
                             kept=len(posts),hits=posts.right.sum(),missed=a.right.sum()-posts.right.sum(),
                             chance=len(posts)*a.right.sum()/max(1,len(a))))
    cal=pd.DataFrame(rows)
    changes=[]
    size=len(months)
    draw=np.random.default_rng(261234).integers(0,size,(10000,size))
    for s in SIDES:
        m=cal[(s==0)|(cal.side==s)].groupby('month').sum().reindex(months)
        den=m.kept.values[draw].sum(axis=1)
        num=(m.hits-m.chance).values[draw].sum(axis=1)
        good=den>0
        lo,hi=np.quantile(num[good]/den[good],[.025,.975])
        n=m.kept.sum()
        changes.append(dict(clock=clock,side=s,n=n,right=m.hits.sum(),expected=m.chance.sum(),
                            accuracy=m.hits.sum()/n,baseline=m.chance.sum()/n,
                            delta=(m.hits.sum()-m.chance.sum())/n,low=lo,high=hi,
                            keep_share=n/m.n.sum(),lost_right=m.missed.sum(),draws=good.sum()))
    return cal,pd.DataFrame(changes)


def build(z):
    summaries,years,waves,monthly,effect=[],[],[],[],[]
    reference=pd.read_csv(ROOT/'valuation/waves.csv')
    for clock in CLOCKS:
        g=z[z.clock==clock]
        months=pd.date_range('2025-12-01' if clock==89 else '2023-12-01','2026-11-01',freq='MS').strftime('%Y-%m')
        cal,comparison=compare(g,clock,months)
        monthly.append(cal)
        effect.append(comparison)
        for label,v in parts(g):
            for s in SIDES:
                a=v if s==0 else v[v.side==s]
                key=dict(clock=clock,subset=label,side=s)
                summaries.append(dict(**key,**info(a,len(months),clock)))
                for year in sorted(g.period.unique()):
                    years.append(dict(**key,period=year,**info(a[a.period==year],12,clock)))
            if clock!=89 and label in ['original','kept','skipped']:
                for result in coverage(v,reference,clock//60):
                    waves.append(dict(clock=clock,subset=label,**result))
    diffs=pd.concat(effect,ignore_index=True)
    main=diffs[diffs.clock==120]
    pooled=diffs[diffs.side==0].set_index('clock')
    flags=dict(volume=pooled.loc[120,'n']>=720,sides=main.n.min()>=100,accuracy=(main.accuracy>=.70).all(),
               lead_vs_random=pooled.loc[120,'low']>0,delayed=pooled.loc[300,'delta']>0,
               trades=pooled.loc[89,'delta']>0)
    return dict(summary=pd.DataFrame(summaries),years=pd.DataFrame(years),monthly=pd.concat(monthly),
                effect=diffs,waves=pd.DataFrame(waves),checks=pd.DataFrame([flags]))


if __name__=='__main__':
    assert __debug__
    cache,path=map(Path,sys.argv[1:])
    ledger=data(cache)
    tables=build(ledger)
    path.mkdir(exist_ok=False)
    ledger.to_csv(path/'ledger.csv.gz',index=False,compression=ZIP)
    for name,frame in tables.items():
        frame.to_csv(path/(name+'.csv'),index=False)
    print(tables['effect'].to_string(index=False))
    print(tables['checks'].to_string(index=False))
