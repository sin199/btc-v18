"""FA05 independent check, including costs, timestamps and the timing of the first touch."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from check_inputs import M, ROOT, series, utc
from check_prices import at_price, detect
from check_results import eq

ORIGIN=utc('2021-11-01')
LAST=utc('2025-12-01')
PATH=ROOT/'received_result'


def decision_checks(lock,frozen,bars,active):
    candidates=frozen[frozen.S==1]
    assert lock.t.is_unique and np.array_equal(lock.t,candidates.t)
    assert np.array_equal(lock.side,candidates.S_side)
    for r in lock.itertuples():
        k=(r.t-ORIGIN)//M
        assert r.decided==ORIGIN+(k+1)*M
        assert r.reference==bars[k-1,3]
        if not active[k]:
            assert r.observed==-1 and r.state=='missing' and r.keep==0
            continue
        assert r.observed==bars[k,3]
        move=(r.observed-r.reference)*r.side*10000
        state='inside'
        if move>=r.reference*5:
            state='ahead'
        if move<=-r.reference*5:
            state='against'
        assert state==r.state and (move<5*r.reference)==r.keep


def rows(cache,frame):
    p=series(cache,'perp')
    ok=p[:,5]>0
    prices=np.rint(p[:,1:5]*100).astype(np.int64)
    rates=series(cache,'fee')
    marks=series(cache,'mark')
    lock=pd.read_csv(ROOT/'received.csv')
    frozen=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    decision_checks(lock,frozen,prices,ok)
    source=pd.read_csv(ROOT/'raw_result/arrival.csv.gz')
    source=source[source.delay==89].set_index('t')
    assert not frame.duplicated(['clock','t']).any()
    for clock in (120,300,89):
        block=frame[frame.clock==clock]
        issued=lock if clock!=89 else lock[lock.t>=LAST]
        pd.testing.assert_frame_equal(block[list(lock)].reset_index(drop=True),issued.reset_index(drop=True))
        compare=frozen.set_index('t').loc[block.t]
        assert np.array_equal(block.F_side,compare.F_side) and np.array_equal(block.s,compare.s)
        for r in block.itertuples():
            ts=pd.Timestamp(r.t,unit='ms')
            assert ts.strftime('%Y-%m')==r.month and r.period==ts.year+(ts.month==12)
            start=r.t+clock*1000
            assert start>r.decided
            if clock==89:
                q=source.loc[r.t]
                eq(r,entry=q.entry,exit=q.exit,paid=q.paid,fund=q.fund)
                assert pd.isna(r.first) and pd.isna(r.late) and not r.early and not r.wrong_first
            else:
                i=(start-ORIGIN)//M
                k=(r.t-ORIGIN)//M
                j=i+30
                a=prices[i,0]/100 if ok[i] else np.nan
                b=prices[j,0]/100 if ok[j] else np.nan
                left,right=np.searchsorted(rates[:,0],[start,start+30*M],side='right')
                cash=sum(marks[np.searchsorted(marks[:,0],t)-1,1]*rate for t,rate in rates[left:right])
                eq(r,entry=a,exit=b,paid=right-left,fund=cash*10000/a)
                valid=ok[k:i].all()
                late=valid and any(at_price(r.reference,*prices[h,1:3]) for h in range(k,i))
                d,elapsed=detect(prices,i,ok)
                if not valid:
                    d,elapsed=3,-1
                eligible=d in [1,-1] and elapsed>=5 and not late
                eq(r,late=int(late),first=d,lead=elapsed,opportunity=int(eligible))
                assert r.early==(eligible and d==r.side)
                assert r.wrong_first==(eligible and d==-r.side)
            x,y=r.entry,r.exit
            change=y-x
            assert r.right==(change*r.side>0) and r.fade==(change*r.s<0) and r.F==(r.F_side*change>0)
            assert r.up==(change>0) and r.down==(change<0)
            exact=(np.isfinite(change) and r.side*(round(y*100)-round(x*100))*10000>=5*round(x*100))
            assert r.five==exact
            gross=change*r.side*10000/x
            net=gross-r.side*r.fund
            eq(r,gross_bp=gross,net_bp=net-7*(1+y/x),stress_bp=net-15*(1+y/x))


def subset(frame,r):
    z=frame[frame.clock==r.clock]
    if r.subset=='original':
        return z
    if r.subset in ('kept','skipped'):
        return z[z.keep==int(r.subset=='kept')]
    return z[z.state==r.subset]


def checks(frame):
    counts={}
    for name in ('summary','years'):
        data=pd.read_csv(PATH/(name+'.csv'))
        for r in data.itertuples():
            a=subset(frame,r)
            if name=='years':
                a=a[a.period==r.period]
            if r.side:
                a=a[a.side==r.side]
            months=12 if name=='years' or r.clock==89 else 36
            eq(r,n=len(a),monthly=len(a)/months,right=a.right.sum(),accuracy=a.right.mean(),fade=a.fade.sum(),
               F=a.F.sum(),long_correct=a.up.sum(),short_correct=a.down.sum(),five=a.five.sum(),
               unknown=a.gross_bp.isna().sum(),flat=(a.entry==a.exit).sum(),priced=a.net_bp.count(),
               fund_events=a.paid.sum(),gross=a.gross_bp.mean(),net=a.net_bp.mean(),stress=a.stress_bp.mean())
            if r.clock!=89:
                eq(r,late=a.late.sum(),early=a.early.sum(),early_right=(a.early&a.right).sum(),
                   opposite_first=a.wrong_first.sum())
        counts[name]=len(data)
    calendar=pd.read_csv(PATH/'monthly.csv')
    groups=frame.groupby(['clock','side','month'])
    for r in calendar.itertuples():
        key=(r.clock,r.side,r.month)
        g=groups.get_group(key) if key in groups.groups else frame.head(0)
        w=g.keep==1
        eq(r,n=len(g),correct=g.right.sum(),kept=w.sum(),hits=(w&g.right).sum(),
           missed=(~w&g.right).sum(),chance=w.sum()*g.right.sum()/max(len(g),1))
    counts['months']=len(calendar)
    effect=pd.read_csv(PATH/'effect.csv')
    for r in effect.itertuples():
        v=calendar[(calendar.clock==r.clock)&((r.side==0)|(calendar.side==r.side))]
        g=v.groupby('month').sum(numeric_only=True)
        n=len(g)
        assert n==(12 if r.clock==89 else 36)
        random=np.random.default_rng(261234).integers(0,n,(10000,n))
        w=np.array([np.bincount(row,minlength=n) for row in random])
        den=w@g.kept.values
        gain=w@(g.hits-g.chance).values
        lo,hi=np.quantile(gain[den>0]/den[den>0],[.025,.975])
        eq(r,n=g.kept.sum(),expected=g.chance.sum(),right=g.hits.sum(),lost_right=g.missed.sum(),
           low=lo,high=hi,delta=(g.hits-g.chance).sum()/g.kept.sum(),baseline=g.chance.sum()/g.kept.sum(),
           accuracy=g.hits.sum()/g.kept.sum(),keep_share=g.kept.sum()/g.n.sum(),draws=(den>0).sum())
    counts['effect']=len(effect)
    waves=pd.read_csv(ROOT/'valuation/waves.csv')
    coverage=pd.read_csv(PATH/'waves.csv')
    for r in coverage.itertuples():
        a=subset(frame,r)
        w=waves[(waves.side==r.move)|(r.move==0)]
        result=[]
        for t,s in zip(a.t,a.side):
            i,j=np.searchsorted(w.touch,[t+1000*r.clock+5*M,t+1000*r.clock+30*M+1])
            assert j<=i+1
            if i<j:
                result.append(int(w.side.iat[i]==s))
        eq(r,waves=len(w),same=sum(result),opposite=len(result)-sum(result),missed=len(w)-len(result))
    counts['wave_cells']=len(coverage)
    return counts


if __name__=='__main__':
    assert __debug__
    frame=pd.read_csv(PATH/'ledger.csv.gz')
    rows(Path(sys.argv[1]),frame)
    checks_done=dict(ledger=len(frame),**checks(frame))
    with Path(sys.argv[2]).open('x') as out:
        print(json.dumps(checks_done,sort_keys=True,indent=2),file=out)
    print(checks_done)
