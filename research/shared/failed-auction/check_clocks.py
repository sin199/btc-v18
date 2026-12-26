"""Independent FA06 audit using the raw time slices, calendar counting and signed integer prices."""
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from check_inputs import ROOT, M, utc, series

DAY=1440*M
ORIGIN=utc('2021-11-01')
CUT=utc('2025-12-01')
CLOCKS=[15,45,75,89]
NMONTHS={'prior':24,'published_year':12,'full':36}
RESULTS=ROOT/'clock_result'


def assert_row(r,**data):
    for key,expected in data.items():
        value=getattr(r,key)
        assert np.isclose(value,expected,rtol=0,atol=1.e-8,equal_nan=True),(key,value,expected,r[:4])


def quote_audit(cache,p,dates):
    expected=sorted(t+1000*s+M*h for t in dates for s in CLOCKS for h in [0,30])
    proof=pd.read_csv(ROOT/'clock_prices/neighbors.csv.gz')
    assert proof.due.tolist()==expected
    valid={}
    mismatches=[]
    reasons=Counter()
    for d,group in proof.groupby(proof.due//DAY):
        tag='clock_fills' if d*DAY<CUT else 'fills'
        date=str(pd.Timestamp(d*DAY,unit='ms').date())
        with np.load(cache/tag/(date+'.npz'),allow_pickle=False) as source:
            tape=source['ticks']
            ordered=np.ascontiguousarray(tape[:,1])
        for minute,z in group.groupby(group.due//M):
            start=minute*M
            q1,q2=np.searchsorted(ordered,[start,start+M])
            data=tape[q1:q2]
            candle=p[(start-ORIGIN)//M]
            assert candle[0]==start
            if len(data):
                price=data[:,2]
                vol=data[:,3]
                actual=[price[0],price.max(),price.min(),price[-1],vol.sum(),vol[data[:,4]==1].sum()]
                official=np.rint(candle[[1,2,3,4,5,7]]*[100,100,100,100,1000000,1000000])
                if not np.array_equal(actual,official):
                    mismatches.append(int(start))
            else:
                mismatches.append(int(start))
            for r in z.itertuples():
                left=data[data[:,1]<r.due]
                right=data[data[:,1]>=r.due]
                before=left[-1,:3].tolist() if len(left) else [-1,-1,-1]
                after=right[0,:3].tolist() if len(right) else [-1,-1,-1]
                assert before==[r.prev_id,r.prev_ms,r.prev_cents]
                assert after==[r.trade_id,r.ms,r.cents]
                reason='ok'
                if not len(left) or not len(right):
                    reason='unbracketed'
                elif after[0]-before[0]!=1:
                    reason='gap'
                elif after[1]-r.due>5000:
                    reason='late'
                elif candle[5]<=0 or not round(candle[3]*100)<=after[2]<=round(candle[2]*100):
                    reason='outside'
                reasons[reason]+=1
                assert r.reason==reason
                valid[r.due]=(r.ms,r.cents,reason) if reason=='ok' else (np.nan,np.nan,reason)
    assert len(valid)==9240
    return valid,dict(brackets=len(valid),status=dict(reasons),minute_mismatches=mismatches)


def outcome_audit(paths,valid,marks,funding,decisions):
    assert len(paths)==4620 and not paths.duplicated(['t','clock']).any()
    assert set(paths.t)==set(decisions.index) and set(paths.clock)==set(CLOCKS)
    assert np.array_equal(paths.side,decisions.loc[paths.t,'S_side'])
    settle={int(t):rate for t,rate in funding}
    for r in paths.itertuples():
        a=r.t+r.clock*1000
        st,x,reason_a=valid[a]
        en,y,reason_b=valid[a+30*M]
        assert (reason_a,reason_b)==(r.issue_in,r.issue_out)
        known=np.isfinite(x+y)
        assert_row(r,entry_ms=st,exit_ms=en,entry_cents=x,exit_cents=y,known=int(known))
        if not known:
            assert r.paid==r.right==r.five==r.direction==r.flat==0
            assert np.isnan([r.gross,r.fund,r.net,r.stress]).all()
            continue
        side=r.side
        # First 8-hour UTC boundary strictly after the observed start print.
        next_time=((st//(480*M))+1)*480*M
        paid=int(next_time<=en)
        cost=0.
        if paid:
            idx=(next_time-ORIGIN)//M-1
            assert marks[idx,0]+M==next_time
            cost=settle[next_time]*marks[idx,1]*1000000/x
        delta=side*(y-x)
        signed=10000*delta/x
        assert_row(r,direction=int(y>x)-int(y<x),right=int(delta>0),five=int(10000*delta>=5*x),
                   flat=int(x==y),paid=paid,fund=cost,gross=signed,net=signed-side*cost-7*(1+y/x),
                   stress=signed-side*cost-15*(1+y/x))
    return dict(ledger=len(paths),complete=int(paths.known.sum()),funded=int(paths.paid.sum()))


def assert_rates(r,a,months):
    d=np.sign(a.exit_cents-a.entry_cents)
    gain=(d*a.side>0)
    unknown=d.isna()
    assert_row(r,n=len(a),monthly=len(a)/months,right=gain.sum(),accuracy=gain.mean(),known=(~unknown).sum(),
               known_only=gain[~unknown].mean(),upper=(gain|unknown).mean(),unknown=unknown.sum(),
               up=(d==1).sum(),down=(d==-1).sum(),flat=(d==0).sum(),fade=(d*a.s<0).sum(),
               F=(d*a.F_side>0).sum(),five=a.five.sum(),gross=a.gross.mean(),paid=a.paid.sum(),
               net_n=a.net.count(),net=a.net.mean(),stress=a.stress.mean())


def interval(r,num,den,index):
    a=num[index].sum(axis=1)
    b=den[index].sum(axis=1)
    sample=a[b>0]/b[b>0]
    low,high=np.percentile(sample,[1.25,98.75])
    assert_row(r,low=low,high=high,delta=num.sum()/den.sum(),draws=len(sample))


def tables(rows,decisions):
    lock=pd.read_csv(ROOT/'received.csv').set_index('t')
    d=rows.join(decisions[['s','F_side']],on='t').join(lock[['keep']],on='t')
    d['month']=pd.to_datetime(d.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    full=pd.read_csv(RESULTS/'monthly.csv')
    def sub(r):
        a=d if r.span=='full' else d[(d.t<CUT)==(r.span=='prior')]
        return a if not r.side else a[a.side==r.side]
    summary=pd.read_csv(RESULTS/'summary.csv')
    assert len(summary)==54
    for r in summary.itertuples():
        q=sub(r)
        z=q[q.clock==r.clock]
        if r.group!='all':
            assert r.clock==89
            z=z[z.keep==int(r.group=='kept')]
        assert_rates(r,z,NMONTHS[r.span])
    assert len(full)==72 and not full.duplicated(['month','side']).any()
    for r in full.itertuples():
        z=d[(d.month==r.month)&(d.side==r.side)&(d.clock==89)]
        good=z.keep==1
        expected=z.right.sum()*good.sum()/max(len(z),1)
        assert_row(r,n=len(z),correct=z.right.sum(),kept=good.sum(),hits=z.right[good].sum(),
                   lost=z.right[~good].sum(),expected=expected)
    saved={}
    for name in ['latency','cancel','robust']:
        records=pd.read_csv(RESULTS/(name+'.csv'))
        assert len(records)==9 and not records.duplicated(['span','side']).any()
        for r in records.itertuples():
            a=sub(r)
            n=NMONTHS[r.span]
            ids=np.random.default_rng(261235).integers(0,n,(10000,n))
            cal=full if r.span=='full' else full[(full.month<'2025-12')==(r.span=='prior')]
            cal=cal[(r.side==0)|(cal.side==r.side)].groupby('month').sum()
            assert len(cal)==n
            if name=='robust':
                z=a.pivot(index='t',columns='clock',values='direction')[CLOCKS].values
                price=a.pivot(index='t',columns='clock',values='known')[CLOCKS].values
                f=a.groupby('t').five.sum().eq(4)
                ok=price.all(axis=1)
                hits=a.groupby('t').right.sum().values
                v=z[ok]
                assert_row(r,n=len(z),priced=len(v),all_right=(hits==4).sum(),all_five=f.sum(),
                           all_wrong=(hits[ok]==0).sum(),both_directions=((v==1).any(1)&(v==-1).any(1)).sum(),
                           flat=(v==0).any(1).sum(),flips=(abs(np.diff(v,axis=1))==2).sum())
            elif name=='cancel':
                assert_row(r,n=cal.n.sum(),kept=cal.kept.sum(),right=cal.hits.sum(),
                           lost=cal.lost.sum(),expected=cal.expected.sum(),accuracy=cal.hits.sum()/cal.kept.sum(),
                           uniform=cal.expected.sum()/cal.kept.sum())
                interval(r,(cal.hits-cal.expected).values,cal.kept.values,ids)
            elif name=='latency':
                x=a[a.clock==15].set_index('t')
                y=a[a.clock==89].set_index('t').reindex(x.index)
                good=(x.known+y.known)==2
                first=x[good]
                later=y[good]
                hit=first.right
                bridge=((first.exit_cents-later.entry_cents)*first.side>0).astype(int)
                delta=later.right-hit
                assert_row(r,n=len(x),paired=good.sum(),unpaired=(~good).sum(),at15=hit.sum(),
                           entry_only=bridge.sum(),at89=later.right.sum(),initial=(bridge-hit).sum(),
                           ending=(later.right-bridge).sum(),gain=(delta>0).sum(),loss=(delta<0).sum(),
                           acc15=hit.mean(),acc89=later.right.mean())
                m=delta.groupby(first.month).agg(['sum','size']).reindex(cal.index,fill_value=0)
                interval(r,m['sum'].values,m['size'].values,ids)
            if r.span=='prior' and r.side==0:
                saved[name]=r
    result=pd.read_csv(RESULTS/'replication.csv').iloc[0]
    assert result.delay_loss_repeats==(saved['latency'].high<0)
    assert result.cancel_lift_repeats==(saved['cancel'].low>0)
    criteria=pd.read_csv(RESULTS/'checks.csv')
    for r in criteria.itertuples():
        z=summary[(summary.span==r.span)&(summary.clock==89)&(summary.group==r.group)]
        assert r.frequency==(z.monthly.max()>=20) and r.both_n==(z.n.min()>=100)
        assert r.precision==(z.accuracy>=.70).all() and r.best_possible==(z.upper>=.70).all()
    return dict(summary=len(summary),calendar=len(full),paired_and_robust=27,criteria=len(criteria))


def main(cache):
    frozen=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    calls=frozen[frozen.S==1].set_index('t')
    perp,mark,fee=[series(cache/'raw',key) for key in ('perp','mark','fee')]
    valid,details=quote_audit(cache,perp,calls.index)
    rows=pd.read_csv(ROOT/'clock_prices/ledger.csv.gz')
    outcome=outcome_audit(rows,valid,mark,fee,calls)
    return dict(**details,**outcome,**tables(rows,calls))


if __name__=='__main__':
    assert __debug__
    checks=main(Path(sys.argv[1]))
    with Path(sys.argv[2]).open('x') as out:
        print(json.dumps(checks,indent=2,sort_keys=True),file=out)
    print(checks)
