"""Post-hoc attribution only. Never feed these comparisons back into thresholds."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np

HERE = Path(__file__).resolve().parent
WEEK = 604800000


def contrast(f,rule,side,start,end):
    a = f[f.breadth.eq('sent')]
    if side:
        a = a[a.breadth_raw==side]
    if rule=='btc_clock':
        b = f[f.btc.eq('sent')]
        if side:
            b = b[b.btc_raw==side]
        other = b.btc_raw
    else:
        b = a
        other = -a.hour
    assert other.abs().eq(1).all() and a.complete.all() and b.complete.all()
    buckets = np.zeros((len(range(start,end,WEEK)),4),dtype=int)
    for offset,g,s in [(0,a,a.breadth_raw),(2,b,other)]:
        i = ((g.t-1-start)//WEEK).to_numpy()
        np.add.at(buckets[:,offset],i,1)
        np.add.at(buckets[:,offset+1],i,(g.gross89*s>0).astype(int))
    n,w,m,v = buckets.sum(0)
    rng = np.random.default_rng(2320)
    simulated = np.vstack([buckets[rng.integers(len(buckets),size=(500,len(buckets)))].sum(1)
                           for _ in range(20)])
    i,j,k,l = simulated.T
    valid = (i>0)&(k>0)
    if valid.any():
        lo,hi = np.quantile(j[valid]/i[valid]-l[valid]/k[valid],[.025,.975])
    else:
        lo,hi = np.nan,np.nan
    return dict(baseline=rule,side=side,sent=n,correct=w,other_sent=m,other_correct=v,
                delta=w/n-v/m if n*m else np.nan,low=lo,high=hi,draws=int(sum(valid)))


def run(target):
    data = pd.read_csv(HERE.parent/'wave/results/data.csv')
    rows = []
    for label,directory in [('full','results'),('quiet','quiet_results')]:
        ledger = pd.read_csv(HERE/directory/'ledger.csv.gz')
        for name,main in [('main',True),('2026',False)]:
            f = ledger[ledger.year.lt(2026)==main]
            bounds = data[data.year.lt(2026)==main]
            start,end = int(bounds.start_ms.min()),int(bounds.end_ms.max())
            for k,frame in f.groupby('venue'):
                partner = f[(f.venue!=k)&(f.breadth=='sent')]
                for s in (0,1,-1):
                    issued = frame[frame.breadth=='sent']
                    if s:
                        issued = issued[issued.breadth_raw==s]
                    overlap = issued.merge(partner,on=['t','breadth_raw'],validate='1:1')
                    for rule in ['opposite_hour','btc_clock']:
                        rows.append(dict(variant=label,period=name,venue=k,peer_same=len(overlap),
                                         **contrast(frame,rule,s,start,end)))
    pd.DataFrame(rows).to_csv(target,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
