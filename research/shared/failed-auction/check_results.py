"""Recompute receipt, calendar, delay, omission, coverage and budget results from frozen evidence."""
from collections import defaultdict, deque
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from check_inputs import ROOT, M, utc

D=1440*M
START=utc('2025-12-01')
EVAL=utc('2024-06-01')
END=utc('2026-12-01')
N=(END-START+7*D-1)//(7*D)
RAW=['RX','RI','BX','BI']


def eq(r,**fields):
    for k,v in fields.items():
        x=getattr(r,k)
        assert np.isclose(x,v,rtol=0,atol=1e-8,equal_nan=True),(r[:6],k,x,v)


def aligned():
    issued=pd.read_csv(ROOT/'locked/decisions.csv.gz',float_precision='round_trip')
    book=issued[issued.t>=START].set_index('t').copy()
    for path,keys in [('outside.csv',['X','I']),('reconciled/lock.csv.gz',RAW)]:
        z=pd.read_csv(ROOT/path).set_index('t')
        assert z.index.equals(book.index)
        for key in keys:
            book[key]=z[key]
            book[key+'_side']=-book.s
            assert np.all(np.diff(book.index[book[key]==1])>=60*M)
    book['month']=pd.to_datetime(book.index,unit='ms').strftime('%Y-%m')
    return book


def resample(index,values,draws,alpha=.025):
    totals=np.bincount(index,minlength=draws.max()+1)
    hits=np.bincount(index,weights=values,minlength=len(totals))
    den=totals[draws].sum(axis=1)
    num=hits[draws].sum(axis=1)
    nz=den>0
    return np.quantile(num[nz]/den[nz],[alpha,1-alpha])


def summarize(r,z,side):
    ret=z.exit-z.entry
    gross=ret*side/z.entry*10000
    fees=(z.exit+z.entry)/z.entry
    hit=ret*side>0
    net=gross-z.fund*side
    eq(r,n=len(z),right=hit.sum(),accuracy=hit.mean(),unknown=ret.isna().sum(),
       gross=gross.mean(),net=(net-7*fees).mean(),stress=(net-15*fees).mean(),fade=(-z.s*ret>0).sum())
    if hasattr(r,"flat"):
        eq(r,flat=(ret==0).sum())
    return hit


def verify_seconds(book,frames,outdir,key):
    summary=pd.read_csv(ROOT/outdir/'summary.csv')
    cal=pd.read_csv(ROOT/outdir/'calendar.csv')
    draws=np.random.default_rng(261231).integers(0,N,(10000,N))
    arr=frames[key]
    for r in summary.itertuples():
        t=book[(book[r.rule]==1)&((r.side==0)|(book[r.rule+'_side']==r.side))]
        z=t.join(arr[r.delay_sec])
        y=z[r.rule+'_side']
        hit=summarize(r,z,y)
        returns=z.exit-z.entry
        eq(r,funding_events=z.paid.sum(),net_n=(z.gross-z.fund).count(),
           up=(returns>0).sum(),down=(returns<0).sum(),push=(z.s*returns>0).sum(),
           **{p:(z[p+'_side']*returns>0).sum() for p in 'PFS'})
        if len(t):
            low,high=resample((z.index-START)//(7*D),hit,draws)
            eq(r,low=low,high=high)
        if key=='individual':
            old=frames['aggregate'][r.delay_sec].loc[t.index]
            other=(old.exit-old.entry)*y>0
            eq(r,agg_same_times=other.sum(),raw_only=(hit&~other).sum(),agg_only=(other&~hit).sum())
        if not r.side:
            sel=cal[(cal.rule==r.rule)&(cal.delay_sec==r.delay_sec)]
            assert len(sel)==sel.month.nunique()==12
            for a in sel.itertuples():
                mask=z.month==a.month
                eq(a,n=mask.sum(),right=(hit&mask).sum(),accuracy=hit[mask].mean(),
                   long_n=(mask&(y>0)).sum(),short_n=(mask&(y<0)).sum(),
                   long_right=(mask&(y>0)&hit).sum(),short_right=(mask&(y<0)&hit).sum())
    return dict(summary=len(summary),calendar=len(cal))


def verify_latency(book,frames):
    latency=pd.read_csv(ROOT/'raw_result/latency.csv')
    draws=np.random.default_rng(261232).integers(0,N,(10000,N))
    for r in latency.itertuples():
        t=book[(book[r.rule]==1)&((r.side==0)|(book[r.rule+'_side']==r.side))]
        x,y=frames[r.feed][15].loc[t.index],frames[r.feed][89].loc[t.index]
        a=x[['entry','exit']].join(y[['entry','exit']],lsuffix='1',rsuffix='2').dropna()
        eq(r,n=len(t),paired=len(a))
        if not len(a):
            continue
        s=book.loc[a.index,r.rule+'_side']
        first=(s*(a.exit1-a.entry1)>0).astype(int)
        mid=(s*(a.exit1-a.entry2)>0).astype(int)
        last=(s*(a.exit2-a.entry2)>0).astype(int)
        change=last-first
        lo,hi=resample((a.index-START)//(7*D),change,draws)
        eq(r,at15=first.sum(),at89=last.sum(),only_entry_moved=mid.sum(),entry_net=mid.sum()-first.sum(),
           exit_net=last.sum()-mid.sum(),diff=change.mean(),low=lo,high=hi,loss=(change<0).sum(),
           gain=(change>0).sum(),avg_adverse_entry_bp=(s*(a.entry2-a.entry1)*10000/a.entry1).mean())
    return len(latency)


def verify_lead(book,folder):
    tape=pd.read_csv(ROOT/'valuation/prices.csv.gz').set_index(['delay','t'])
    waves=pd.read_csv(ROOT/'valuation/waves.csv')
    waves=waves[waves.anchor>=START]
    rows=pd.read_csv(ROOT/folder/'lead.csv')
    for r in rows.itertuples():
        g=book[(book[r.rule]==1)&((r.side==0)|(book[r.rule+'_side']==r.side))]
        s=g[r.rule+'_side']
        y=tape.loc[r.delay_min].loc[g.index]
        ok=y.opportunity==1
        good=ok&(s==y['first'])
        hit=(y.exit30-y.entry)*s>0
        eq(r,n=len(g),early=good.sum(),wrong_first=(ok&(s==-y['first'])).sum(),
           early_and_right=(hit&good).sum(),late=y.late.sum(),right=hit.sum(),
           unknown=y['first'].eq(3).sum(),both=y['first'].eq(2).sum(),no_touch=y['first'].eq(0).sum())
    coverage=pd.read_csv(ROOT/folder/'waves.csv')
    for r in coverage.itertuples():
        events=waves[(r.move==0)|(waves.side==r.move)]
        g=book[book[r.rule]==1]
        found={}
        for t,s in zip(g.index,g[r.rule+'_side']):
            a=t+(r.delay_min+5)*M
            b=t+(r.delay_min+30)*M
            first,last=np.searchsorted(events.touch.values,[a,b+1])
            assert last-first<=1
            if last>first:
                assert first not in found
                found[first]=int(s==events.side.iat[first])
        eq(r,waves=len(events),same=sum(found.values()),opposite=len(found)-sum(found.values()),
           missed=len(events)-len(found))
    return len(rows)+len(coverage)


def budget_lock():
    issued=pd.read_csv(ROOT/'locked/decisions.csv.gz',float_precision='round_trip')
    frozen=pd.read_csv(ROOT/'budget.csv',float_precision='round_trip').set_index(['rule','t'])
    assert frozen.index.is_unique
    bank=defaultdict(deque)
    seen=0
    for r in issued.itertuples():
        for label in 'PFS':
            if not getattr(r,label):
                continue
            s=getattr(r,label+'_side')
            x=max(getattr(r,label+'_long'),getattr(r,label+'_short'))
            q=bank[label,s]
            while q and r.t-q[0][0]>180*D:
                q.popleft()
            if r.t>=EVAL:
                a=frozen.loc[(label,r.t)]
                better=sum(v>=x for _,v in q)
                assert a.side==s and a.score==x and a.history_n==len(q)
                assert a.no_lower_count==better and bool(a.kept)==(better<=59)
                seen+=1
            q.append((r.t,x))
    assert seen==len(frozen)
    return frozen.reset_index().merge(issued[['t','s']],on='t',validate='many_to_one')


def verify_budget(budget,mode):
    folder=ROOT/('budget_'+mode)
    month=mode=='min'
    left=EVAL if month else START
    months=30 if month else 12
    draws=np.random.default_rng(261233).integers(months,size=(10000,months))
    p=pd.read_csv(ROOT/('valuation/prices.csv.gz' if month else 'raw_result/arrival.csv.gz'))
    if month:
        p=p.rename(columns={'exit30':'exit','fund30':'fund'})
    z=budget[budget.t>=left].merge(p,on='t')
    assert len(z)==2*(budget.t>=left).sum()
    z['month']=pd.to_datetime(z.t,unit='ms').dt.strftime('%Y-%m')
    z['correct']=(z.exit-z.entry)*z.side>0
    if not month:
        x,y=z.entry.mul(100).round(),z.exit.mul(100).round()
        z['strong']=(y-x)*z.side*10000>=5*x
        dual=z.groupby(['rule','t'])[['correct','strong']].all()
    rows=pd.read_csv(folder/'summary.csv')
    for r in rows.itertuples():
        sub=z[(z.rule==r.rule)&(z.delay==r.delay)&((r.side==0)|(z.side==r.side))]
        if r.group!='issued':
            sub=sub[sub.kept==int(r.group=='kept')]
        hit=summarize(r,sub,sub.side)
        eq(r,per_month=len(sub)/months,priced=(sub.exit-sub.entry-sub.fund).count())
        if month:
            ok=sub.opportunity.eq(1)
            eq(r,early=(ok&(sub['first']==sub.side)).sum(),opposite_first=(ok&(sub['first']==-sub.side)).sum(),
               early_right=(ok&(sub['first']==sub.side)&hit).sum())
        else:
            q=dual.loc[r.rule].loc[sub.t]
            eq(r,both_right=q.correct.sum(),both_5bp=q.strong.sum())
    monthly=pd.read_csv(folder/'monthly.csv')
    groups=z.groupby(['rule','delay','month','side'])
    for r in monthly.itertuples():
        key=(r.rule,r.delay,r.month,r.side)
        if key in groups.groups:
            a=groups.get_group(key)
            eq(r,n=len(a),correct=a.correct.sum(),keep=a.kept.sum(),hits=a.correct[a.kept==1].sum(),
               expected=a.correct.mean()*a.kept.sum())
        else:
            eq(r,n=0,correct=0,keep=0,hits=0,expected=0)
    random=pd.read_csv(folder/'random_thinning.csv')
    for r in random.itertuples():
        a=monthly[(monthly.rule==r.rule)&(monthly.delay==r.delay)&((r.side==0)|(monthly.side==r.side))]
        c=a.groupby('month').sum(numeric_only=True)
        assert len(c)==months
        num=(c.hits-c.expected).values[draws].sum(axis=1)
        den=c.keep.values[draws].sum(axis=1)
        lo,hi=np.quantile(num[den>0]/den[den>0],[1/120,119/120])
        eq(r,right=c.hits.sum(),uniform=c.expected.sum(),delta=(c.hits.sum()-c.expected.sum())/c.keep.sum(),
           n=c.keep.sum(),low=lo,high=hi,accuracy=c.hits.sum()/c.keep.sum(),
           uniform_rate=c.expected.sum()/c.keep.sum(),n20=(c.keep>=20).sum(),at70=(c.hits/c.keep>=.7).sum())
    return dict(summary=len(rows),monthly=len(monthly),contrasts=len(random))


def run():
    book=aligned()
    frames={}
    for key,path in [('aggregate','arrival'),('individual','raw_result')]:
        arr=pd.read_csv(ROOT/path/'arrival.csv.gz').set_index('t')
        frames[key]={d:arr[arr.delay==d] for d in (15,89)}
    audit={}
    for key,folder in [('aggregate','tick_stats'),('individual','raw_result')]:
        audit[key]=verify_seconds(book,frames,folder,key)
        audit[key]['direction_and_coverage']=verify_lead(book,folder)
    audit['latency']=verify_latency(book,frames)
    selection=budget_lock()
    audit['budget_rows']=len(selection)
    audit['budget_minutes']=verify_budget(selection,'min')
    audit['budget_ticks']=verify_budget(selection,'ticks')
    return audit


if __name__=='__main__':
    assert __debug__
    report=run()
    with Path(sys.argv[1]).open('x') as f:
        print(json.dumps(report,indent=2,sort_keys=True),file=f)
    print(report)
