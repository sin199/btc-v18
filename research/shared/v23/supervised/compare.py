"""Exploratory paired day-block bootstrap. Does not participate in model selection."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from core import CAL, END, D, SYMBOL

def comparison(frame):
    days=np.arange(CAL//D,END//D)
    rng=np.random.default_rng(23)
    starts=rng.integers(0,len(days),(10000,13))
    idx=((starts[:,:,None]+np.arange(7))%len(days)).reshape(10000,-1)[:,:len(days)]
    summary=[]
    for venue in SYMBOL:
        samples={}
        for method in ('V23','hour'):
            x=frame[(frame.venue==venue)&(frame.method==method)].copy()
            x['n']=1.
            x['pre']=x.filled&x.early
            x['first']=x.target_first
            cols=['n','joint','strict_joint','filled','pre','first','bracket']
            a=x.groupby(x.i//D)[cols].sum().reindex(days,fill_value=0).to_numpy(dtype=float)
            agg=np.vstack([a.sum(axis=0),a[idx].sum(axis=1)])
            n,joint,strict,filled,pre,first,bp=agg.T
            samples[method]=dict(joint_rate=joint/n,strict_rate=strict/n,
                                fill_rate=filled/n,early_filled=pre/n,
                                target_per_fill=first/filled,net_per_fill=bp/filled)
        for name,v in samples['V23'].items():
            ref=samples['hour'][name]
            diff=v-ref
            lo,hi=np.quantile(diff[1:],[.025,.975])
            summary.append(dict(venue=venue,metric=name,v23=v[0],hour=ref[0],
                                difference=diff[0],low=lo,high=hi))
    return pd.DataFrame(summary)

if __name__=='__main__':
    d=Path(sys.argv[1])
    report=comparison(pd.read_csv(d/'calls.csv',float_precision='round_trip'))
    report.to_csv(d/'intervals.csv',index=False)
    print(report.round(4).to_string(index=False))
