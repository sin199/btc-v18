"""Reprice matched pairs with the same fixed BTC clock and decompose agreement."""
from pathlib import Path
import sys,subprocess
from archive import ROOT,series
from screen import START,TEST,BREAK,STOP,MIN,HOUR,ZIP
from value import ledger
import pandas as pd
import numpy as np

def summary(x):
    rows=[]
    for (period,d),q in x.groupby(['period','delay']):
        start,end=(START,BREAK-75*MIN) if period=='early' else (TEST,STOP)
        weeks=(end-start)//(168*HOUR)+1
        rng=np.random.default_rng(261227)
        draw=rng.integers(0,weeks,(10000,weeks))
        for side in [0,1,-1]:
            z=q[q.side!=0] if side==0 else q[q.side==side]
            for tag,part in [('all',z),('unmatched',z[z.control==0]),('matched',z[z.control>0]),
                             ('unflagged',z[(z.control>0)&(z.flagged==0)&(z.other_flagged==0)])]:
                row=dict(period=period,delay=d,side=side,subset=tag,n=len(part),
                         btc_hits=part.right.sum(),eth_hits=part.eth_hit.sum(),accuracy=part.right.mean(),
                         missing=int(part.entry.isna().sum()+(part.entry.notna()&part.exit.isna()).sum()),
                         gross=part.gross.mean(),net=part.net.mean(),stress=part.stress.mean(),
                         net_count=int(part.net.count()),eth_net=part.eth_net.mean())
                if tag in ('matched','unflagged'):
                    w=(part.t-start)//(168*HOUR)
                    gain=part.right-part.other_right
                    a=np.bincount(w,weights=gain,minlength=weeks)[draw].sum(1)
                    n=np.bincount(w,minlength=weeks)[draw].sum(1)
                    assert min(n)>0
                    low,high=np.quantile(a/n,[.025,.975])
                    row.update(other_hits=int(part.other_right.sum()),other_rate=part.other_right.mean(),
                               other_gross=part.other_gross.mean(),other_net=part.other_net.mean(),
                               other_stress=part.other_stress.mean(),other_net_count=part.other_net.count(),
                               both=int((part.right*part.other_right).sum()),only_alert=(gain==1).sum(),
                               only_control=(gain==-1).sum(),neither=((part.right+part.other_right)==0).sum(),
                               diff=gain.mean(),low=low,high=high)
                rows.append(row)
    return pd.DataFrame(rows)


def run(cache,out):
    for f in ['PAIRS','LOCK','LEDGER','MATCH']:
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=ROOT,check=True)
    p=pd.read_csv(ROOT/'matched/pairs.csv')
    market,fees=[series(cache,k) for k in ['bt1','fees']]
    issues=pd.read_csv(ROOT/'results/mismatch.csv')
    blocks=[]
    for delay in (1,5):
        def grade(ts,direction):
            g=pd.DataFrame(dict(t=ts,side=direction))
            z=ledger(g,market,fees,issues,delay)
            return z[['entry','exit30','right30','net30','gross30','fund30','stress30','flagged']].rename(columns=lambda k:k.removesuffix('30'))
        alert=grade(p.t,p.side)
        eth=grade(p.t,p.eth)
        has=p[p.control>0]
        other=grade(has.control,has.side).add_prefix('other_')
        blocks.append(pd.concat([p.assign(delay=delay,eth_hit=eth.right,eth_net=eth.net),alert,other],axis=1))
    x=pd.concat(blocks,ignore_index=True)
    prior=pd.read_csv(ROOT/'results/ledger.csv.gz').query('raw_alert==1').set_index(['delay','t'])
    check=x[x.period=='main'].set_index(['delay','t'])
    assert prior.index.equals(check.index)
    np.testing.assert_array_equal(prior.right30,check.eth_hit)
    np.testing.assert_allclose(prior.net30,check.eth_net,atol=1.e-7,rtol=0)
    out.mkdir(exist_ok=False)
    x.to_csv(out/'observations.csv.gz',index=False,compression=ZIP)
    summary(x).to_csv(out/'paired.csv',index=False)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
