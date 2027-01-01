"""Pair on the complete time grid. No selection by price outcome."""
from pathlib import Path
from hashlib import sha256
import sys
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
V23=HERE.parents[1]
sys.path.insert(0,str(HERE.parent))
from evaluate import net, disjoint, bounds, pc, STEP
KEY=['period','venue','h','t']
MONTHS={'early':['2026-08'],'90d':['2026-10','2026-11']}


def paired():
    for line in (HERE/'LOCK.sha256').read_text().splitlines():
        checksum,rel=line.split()
        assert sha256((HERE/rel).read_bytes()).hexdigest()==checksum
    d=pd.read_csv(HERE/'locked/decisions.csv.gz')
    assert not d.duplicated(KEY).any()
    prices=[]
    for period,folder in [('early','replication'),('90d','results')]:
        path=V23/'t9'/folder/('early_ledger.csv.gz' if period=='early' else 'ledger.csv.gz')
        cols=KEY+['delay','w','entry','exit_px','reason','actual']
        a=pd.read_csv(path,usecols=cols+(['fund_bp'] if period=='90d' else []),low_memory=False)
        if period=='early':
            a['fund_bp']=0.
        prices.append(a[a.period.eq(period)&a.delay.isin([2,5])])
    ledger=d.merge(pd.concat(prices),on=KEY+['w'],validate='1:m')
    assert len(ledger)==2*len(d) and not ledger.duplicated(KEY+['delay']).any()
    good=ledger.actual.notna()
    assert good.equals(ledger.reason.isna())
    assert np.isfinite(ledger.loc[good,['entry','exit_px','fund_bp']]).all().all()
    np.testing.assert_array_equal(np.sign(ledger.exit_px-ledger.entry)[good],ledger.actual[good])
    return ledger


def metrics(g,a,b,strong,key):
    period,venue,h,delay=key
    x,y,actual,axis=g[a].to_numpy(),g[b].to_numpy(),g.actual.to_numpy(),g.axis.to_numpy()
    t=g.t.to_numpy()
    assert (np.diff(t)==STEP).all() and np.array_equal(abs(x),abs(y))
    issued=(x!=0)&(g.strong.to_numpy()==1 if strong else True)
    keep=disjoint(t,issued,h)
    take=issued & np.isfinite(actual)
    right=x*actual>0
    hit=y*actual>0
    delta=hit.astype(int)-right.astype(int)
    free=take&keep
    cont=take&(axis*actual>0)
    rev=take&(axis*actual<0)
    lo,hi=bounds(t,take,delta)
    out=dict(period=period,venue=venue,h=h,delay=delay,model=b,
             group='strong' if strong else 'all',slots=len(g),issued=issued.sum(),missing=(issued&~take).sum(),
             n=take.sum(),old=right[take].sum(),new=hit[take].sum(),old_pct=pc(right[take]),
             new_pct=pc(hit[take]),fixed=(delta[take]>0).sum(),broken=(delta[take]<0).sum(),
             gain=delta[take].sum(),gain_pp=pc(delta[take]),low=lo,high=hi,
             space_n=free.sum(),space_gain=delta[free].sum(),spaced_acc=pc(hit[free]),
             cont=cont.sum(),old_cont=right[cont].sum(),new_cont=hit[cont].sum(),
             rev=rev.sum(),old_rev=right[rev].sum(),new_rev=hit[rev].sum(),
             old_balance=(pc(right[cont])+pc(right[rev]))/2,new_balance=(pc(hit[cont])+pc(hit[rev]))/2,
             up=pc(hit[take&(actual==1)]),down=pc(hit[take&(actual==-1)]),
             funded=period=='90d')
    for k in [14,30]:
        out[f'old{k}']=net(g,x,k)[take].mean()
        out[f'new{k}']=net(g,y,k)[take].mean()
    months=pd.to_datetime(t-STEP,unit='ms',utc=True).strftime('%Y-%m')
    out['complete_month_mean']=issued[months.isin(MONTHS[period])].sum()/len(MONTHS[period])
    return out


def run(out):
    z=paired()
    rows=[]
    for key,g in z.groupby(['period','venue','h','delay']):
        g=g.sort_values('t')
        for a,b in [('w','C'),('L','A')]:
            for strong in [False,True]:
                rows.append(metrics(g,a,b,strong,key))
    pd.DataFrame(rows).to_csv(out,index=False,float_format='%.8f')


if __name__=='__main__':
    run(Path(sys.argv[1]))
