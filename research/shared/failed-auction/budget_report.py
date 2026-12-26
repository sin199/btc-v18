"""FA04. Calibrate nothing. Use the previously committed decisions and all months."""
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
MONTHS=pd.date_range('2024-06-01','2026-11-01',freq='MS').strftime('%Y-%m')


def counts(data,months):
    for group,z in [('issued',data),('kept',data[data.kept==1]),('skipped',data[data.kept==0])]:
        for s in (0,1,-1):
            a=z if s==0 else z[z.side==s]
            row=dict(group=group,side=s,n=len(a),per_month=len(a)/len(months),right=a.right.sum(),
                     accuracy=a.right.mean(),fade=a.fade.sum(),unknown=a.entry.isna().sum()+
                     (a.entry.notna()&a.exit.isna()).sum(),gross=a.signed.mean(),net=a.net.mean(),
                     stress=a.stress.mean(),priced=a.net.count())
            if 'early' in a:
                row.update(early=a.early.sum(),opposite_first=a.opposite.sum(),early_right=(a.early&a.right).sum())
            if 'agreed' in a:
                row.update(both_right=a.agreed.sum(),both_5bp=a.room.sum())
            yield row


def chance(data,months,weights):
    parts=[]
    for month in months:
        for s in (1,-1):
            z=data[(data.month==month)&(data.side==s)]
            parts.append(dict(month=month,side=s,n=len(z),correct=z.right.sum(),keep=z.kept.sum(),
                              hits=(z.right*z.kept).sum(),expected=z.right.sum()*z.kept.sum()/max(len(z),1)))
    calendar=pd.DataFrame(parts)
    comparisons=[]
    for s in (0,1,-1):
        c=calendar if not s else calendar[calendar.side==s]
        monthly=c.groupby('month').sum().reindex(months)
        total=monthly.keep.sum()
        den=weights@monthly.keep.values
        diff=monthly.hits-monthly.expected
        ok=den>0
        low,high=np.quantile((weights@diff.values)[ok]/den[ok],[1/120,119/120])
        comparisons.append(dict(side=s,n=total,right=monthly.hits.sum(),uniform=monthly.expected.sum(),
                                accuracy=monthly.hits.sum()/total,uniform_rate=monthly.expected.sum()/total,
                                delta=diff.sum()/total,low=low,high=high,draws=ok.sum(),
                                n20=(monthly.keep>=20).sum(),at70=(monthly.hits/monthly.keep>=.7).sum()))
    return calendar,pd.DataFrame(comparisons)


def grade(a,mode):
    t=a.copy()
    if mode=='minute':
        for k,field in zip(['sign','exit','fund','gross'],['dir30','exit30','fund30','gross30']):
            t[k]=t[field]
        t['early']=t.opportunity.eq(1)&t['first'].eq(t.side)
        t['opposite']=t.opportunity.eq(1)&t['first'].eq(-t.side)
    t['right']=t.sign*t.side>0
    t['fade']=t.sign*t.s<0
    t['signed']=t.gross*t.side
    t['net']=t.signed-t.side*t.fund-7*(1+t.exit/t.entry)
    t['stress']=t.signed-t.side*t.fund-15*(1+t.exit/t.entry)
    if mode=='tick':
        x=t.entry.mul(100).round().fillna(0).astype('int64')
        y=t.exit.mul(100).round().fillna(0).astype('int64')
        t['favorable']=(x>0)&(y>0)&(2000*t.side*(y-x)>=x)
        groups=t.groupby(['rule','t'])
        assert (groups.size()==2).all()
        t['agreed']=groups.right.transform('all')
        t['room']=groups.favorable.transform('all')
    return t


def build(mode):
    assert mode in ('minute','tick')
    for digest in ('LOCK','BUDGET-LOCK','PATHS' if mode=='minute' else 'RAW-RESULTS'):
        subprocess.run(['sha256sum','--quiet','-c',digest+'.sha256'],cwd=ROOT,check=True)
    b=pd.read_csv(ROOT/'budget.csv')
    f=pd.read_csv(ROOT/'locked/decisions.csv.gz',usecols=['t','s'])
    b=b.merge(f,on='t',validate='many_to_one')
    b['month']=pd.to_datetime(b.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    months=MONTHS if mode=='minute' else MONTHS[-12:]
    b=b[b.month.isin(months)]
    data=pd.read_csv(ROOT/('valuation/prices.csv.gz' if mode=='minute' else 'raw_result/arrival.csv.gz'))
    delays=[1,5] if mode=='minute' else [15,89]
    n=len(months)
    samples=np.random.default_rng(261233).integers(n,size=(10000,n))
    weights=np.array([np.bincount(i,minlength=n) for i in samples])
    rows,refs,cals=[],[],[]
    assert not data.duplicated(['t','delay']).any()
    z=grade(b.merge(data,on='t'),mode)
    assert len(z)==len(b)*2
    for rule in 'PFS':
        for d in delays:
            a=z[(z.rule==rule)&(z.delay==d)]
            key=dict(rule=rule,delay=d)
            assert a.t.is_unique
            rows.extend(dict(**key,**row) for row in counts(a,months))
            cal,ref=chance(a,months,weights)
            refs.append(ref.assign(**key))
            cals.append(cal.assign(**key))
    results=pd.DataFrame(rows)
    contrasts=pd.concat(refs,ignore_index=True)
    tables=dict(summary=results,random_thinning=contrasts,monthly=pd.concat(cals,ignore_index=True))
    if mode=='minute':
        tests=[]
        for rule in 'PFS':
            a=results.query("rule==@rule and group=='kept' and delay==1")
            c=contrasts.query('rule==@rule and side==0').set_index('delay')
            tests.append(dict(rule=rule,monthly=a.n.max()>=600,both_sides=a.n.min()>=100,
                              hits=(a.accuracy>=.70).all(),lift=c.loc[1,'low']>0,stable=c.loc[5,'delta']>0))
        tables['checks']=pd.DataFrame(tests)
    return tables


if __name__=='__main__':
    assert __debug__
    _,mode,out=sys.argv
    tables=build(mode)
    path=Path(out)
    path.mkdir(exist_ok=False)
    for name,g in tables.items():
        g.to_csv(path/(name+'.csv'),index=False)
    print(tables['random_thinning'].query('side==0').to_string(index=False))
