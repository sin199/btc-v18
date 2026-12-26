"""Compare four fixed receipt clocks, using a paired 15/89 second test and a separate 89 second screen."""
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd

from anchor import CUT
from clock_prices import CLOCKS
from market import ROOT, utc

START=utc('2023-12-01')
END=utc('2026-12-01')
SPANS=(('prior',START,CUT,24),('published_year',CUT,END,12),('full',START,END,36))
SIDES=(0,1,-1)


def readout():
    for key in ['CLOCK-PATHS','RECEIVED-LOCK','LOCK','RECEIVED-RESULTS']:
        subprocess.run(['sha256sum','-c','--quiet',key+'.sha256'],check=True,cwd=ROOT)
    decisions=pd.read_csv(ROOT/'received.csv',usecols=['t','side','decided','keep'])
    original=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    signal=decisions.merge(original.loc[original.S==1,['t','s','F_side']],on='t',validate='one_to_one')
    rows=pd.read_csv(ROOT/'clock_prices/ledger.csv.gz')
    assert not rows.duplicated(['t','clock']).any() and len(rows)==4620
    assert set(rows.clock.unique())==set(CLOCKS)
    joined=rows.merge(signal,on=['t','side'],validate='many_to_one')
    assert len(joined)==len(rows) and len(signal)==1155
    joined['month']=pd.to_datetime(joined.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    return joined


def summaries(z,nmonths):
    unknown=len(z)-z.known.sum()
    d=z.direction
    return dict(n=len(z),monthly=len(z)/nmonths,right=z.right.sum(),accuracy=z.right.mean(),
                known=z.known.sum(),unknown=unknown,known_only=z.loc[z.known==1,'right'].mean(),
                upper=(z.right.sum()+unknown)/len(z) if len(z) else np.nan,
                up=(d>0).sum(),down=(d<0).sum(),fade=(d*z.s<0).sum(),F=(d*z.F_side>0).sum(),
                five=z.five.sum(),flat=z.flat.sum(),gross=z.gross.mean(),paid=z.paid.sum(),
                net_n=z.net.count(),net=z.net.mean(),stress=z.stress.mean())


def ci(numerator,denominator,w):
    den=w@np.asarray(denominator)
    num=w@np.asarray(numerator)
    valid=den>0
    assert valid.any()
    # Two planned contrasts. Equal tailed 97.5% intervals.
    lo,hi=np.quantile(num[valid]/den[valid],[.0125,.9875])
    return dict(delta=sum(numerator)/sum(denominator),low=lo,high=hi,draws=valid.sum())


def timing(a,b,calendar,w):
    assert np.array_equal(a.t,b.t) and np.array_equal(a.side,b.side)
    pair=(a.known==1)&(b.known==1)
    x,y=a.loc[pair],b.loc[pair]
    c=x.right
    e=y.right
    bridge=((x.exit_cents-y.entry_cents)*x.side>0).astype(int)
    shift=e-c
    by_month=shift.groupby(x.month).agg(['sum','size']).reindex(calendar,fill_value=0)
    return dict(n=len(a),paired=len(x),unpaired=len(a)-len(x),at15=c.sum(),entry_only=bridge.sum(),
                at89=e.sum(),initial=(bridge-c).sum(),ending=(e-bridge).sum(),
                gain=(shift>0).sum(),loss=(shift<0).sum(),acc15=c.mean(),acc89=e.mean(),
                **ci(by_month['sum'],by_month['size'],w))


def persistence(grid):
    # Only price-identifiable nonflat signs can constitute a flip.
    x=grid.pivot(index='t',columns='clock',values='direction')[list(CLOCKS)]
    signs=x.to_numpy()
    known=grid.groupby('t').known.sum().eq(len(CLOCKS))
    flipped=(signs[:,1:]*signs[:,:-1]<0).sum(axis=1)
    valid=known.to_numpy()
    both=(x.min(axis=1)<0)&(x.max(axis=1)>0)
    hits=grid.groupby('t').right.sum()
    room=grid.groupby('t').five.sum()
    return dict(n=len(x),priced=known.sum(),all_right=(hits==4).sum(),all_five=(room==4).sum(),
                all_wrong=((hits==0)&known).sum(),both_directions=(known&both).sum(),
                flips=flipped[valid].sum(),flat=(known&x.eq(0).any(axis=1)).sum())


def calendar_rows(a,months):
    assert (a.t+89000>a.decided).all() and (a.clock==89).all()
    rows=[]
    for month in months:
        for s in (1,-1):
            v=a[(a.month==month)&(a.side==s)]
            k=v[v.keep==1]
            q=v[v.keep==0]
            rows.append(dict(month=month,side=s,n=len(v),correct=v.right.sum(),kept=len(k),hits=k.right.sum(),
                             lost=q.right.sum(),expected=len(k)*v.right.sum()/max(1,len(v))))
    return pd.DataFrame(rows)


def build(all_rows):
    report,shifts,quality,cut,by_month=[],[],[],[],[]
    for span,start,end,length in SPANS:
        selected=all_rows[(all_rows.t>=start)&(all_rows.t<end)]
        days=pd.date_range(pd.Timestamp(start,unit='ms'),periods=length,freq='MS').strftime('%Y-%m')
        rng=np.random.default_rng(261235)
        idx=rng.integers(0,length,(10000,length))
        weights=np.array([np.bincount(draw,minlength=length) for draw in idx])
        months=calendar_rows(selected[selected.clock==89],days)
        if span=='full':
            by_month=months
        for s in SIDES:
            key=dict(span=span,side=s)
            z=selected if not s else selected[selected.side==s]
            clocks={lag:z[z.clock==lag].sort_values('t').reset_index(drop=True) for lag in CLOCKS}
            for lag,block in clocks.items():
                report.append(dict(**key,clock=lag,group='all',**summaries(block,length)))
                if lag==89:
                    for group,test in [('kept',1),('skipped',0)]:
                        report.append(dict(**key,clock=lag,group=group,
                                           **summaries(block[block.keep==test],length)))
            quality.append(dict(**key,**persistence(z)))
            shifts.append(dict(**key,**timing(clocks[15],clocks[89],days,weights)))
            c=months[(months.side==s)|(s==0)].groupby('month').sum().reindex(days)
            cut.append(dict(**key,n=c.n.sum(),kept=c.kept.sum(),right=c.hits.sum(),lost=c.lost.sum(),
                            expected=c.expected.sum(),accuracy=c.hits.sum()/c.kept.sum(),
                            uniform=c.expected.sum()/c.kept.sum(),**ci(c.hits-c.expected,c.kept,weights)))
    summary=pd.DataFrame(report)
    latency=pd.DataFrame(shifts)
    cancel=pd.DataFrame(cut)
    checks=[]
    for span,_,_,_ in SPANS:
        for group in ['all','kept']:
            a=summary[(summary.span==span)&(summary.clock==89)&(summary.group==group)]
            checks.append(dict(span=span,group=group,frequency=a.monthly.max()>=20,both_n=a.n.min()>=100,
                               precision=(a.accuracy>=.70).all(),best_possible=(a.upper>=.70).all(),
                               measured_change=(latency if group=='all' else cancel).query(
                                   'span==@span and side==0').delta.iat[0]))
    # Use only the earlier block for the replication decision.
    prior=latency.query("span=='prior' and side==0").iloc[0]
    first=cancel.query("span=='prior' and side==0").iloc[0]
    validation=pd.DataFrame([dict(earlier_gap=prior.delta,delay_loss_repeats=prior.high<0,
                                  earlier_gain=first.delta,cancel_lift_repeats=first.low>0)])
    past=pd.read_csv(ROOT/'received_result/effect.csv')
    for r in past[past.clock==89].itertuples():
        found=cancel[(cancel.span=='published_year')&(cancel.side==r.side)].iloc[0]
        assert found.kept==r.n and found.right==r.right and found.lost==r.lost_right
        assert abs(found.delta-r.delta)<1.e-12
    return dict(summary=summary,latency=latency,robust=pd.DataFrame(quality),cancel=cancel,monthly=by_month,
                checks=pd.DataFrame(checks),replication=validation)


if __name__=='__main__':
    assert __debug__
    out=Path(sys.argv[1])
    tables=build(readout())
    out.mkdir(exist_ok=False)
    for name,frame in tables.items():
        frame.to_csv(out/(name+'.csv'),index=False)
    for name in ['latency','cancel','robust']:
        print(tables[name].query('side==0').to_string(index=False))
    print(tables['replication'].to_string(index=False))
