"""Hindsight upper bounds from the published test ledger. Return counts, never picked timestamps."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.optimize import Bounds,LinearConstraint,milp
from near.archive import check
from near.inputs import csv
from near.predict import protect

BASE=Path(__file__).resolve().parents[1]
LAGS=[180,360]


def best(t,side,right,mode,need=600,minimum=100):
    """One binary choice per (time, side), and one integer lower bound for both hit counts."""
    n=len(t)
    check((np.diff(t)>=0).all() and right.shape==(n,2),'ordering')
    constraints=[]
    def add(a,b,lo,hi):
        constraints.append(LinearConstraint(np.r_[a,b],lo,hi))
    # These overlapping half-open windows include incompatible signs at one instant.
    for first in np.unique(t):
        mask=(t>=first)&(t<first+3600000)
        if np.count_nonzero(mask)>1:
            add(mask.astype(int),0,0,1)
    if mode=='fixed':
        add(np.ones(n),0,need,need)
        for ok in right.T:
            add(ok,-1,0,np.inf)
        goal=np.r_[np.zeros(n),1]
    elif mode in ('pooled','sides'):
        for mask in ([side==1,side==-1] if mode=='sides' else [np.ones(n,bool)]):
            if mode=='sides':
                add(mask.astype(int),0,minimum,np.inf)
            for ok in right.T:
                add(mask*(10*ok-7),0,0,np.inf)
        goal=np.r_[np.ones(n),0]
    else:
        raise ValueError('mode')
    fit=milp(c=-goal,integrality=np.ones(n+1),bounds=Bounds(0,np.r_[np.ones(n),need]),
             constraints=constraints,options={'mip_rel_gap':0.0})
    check(fit.success and fit.mip_gap<=1.e-12,'non-optimal bound')
    chosen=np.rint(fit.x[:n]).astype(bool)
    count=int(chosen.sum())
    credit=int(right[chosen].sum(axis=0).min())
    check(np.all(np.diff(t[chosen])>=3600000),'cooldown')
    if mode=='fixed':
        check(count==need and credit==round(-fit.fun),'fixed count')
        return credit
    check(count==round(-fit.fun) and 10*credit>=7*count,'overall')
    if mode=='sides':
        for z in (1,-1):
            sel=chosen&(side==z)
            check(sel.sum()>=minimum and 10*right[sel].sum(0).min()>=7*sel.sum(),'sides')
    return count


def run(out):
    protect('COUNT_SCOPE','PRICE_TEST')
    frame=pd.read_csv(BASE/'results/ledger.csv.gz')
    rows=[]
    for policy in ['P','J','Q','PJQ']:
        d=frame[frame.model.isin(list(policy))&frame.lag.isin(LAGS)]
        distinct=d[['t','direction','lag','right']].drop_duplicates()
        pairs=distinct.pivot(index=['t','direction'],columns='lag',values='right').sort_index()
        check(not pairs.isna().any().any(),'missing prices')
        at=pairs.index.get_level_values('t').to_numpy()
        side=pairs.index.get_level_values('direction').to_numpy()
        win=pairs[LAGS].to_numpy(dtype=int)
        upper=pairs.groupby(level='t').max().sum(0)
        fixed,pooled,separate=[best(at,side,win,m) for m in ['fixed','pooled','sides']]
        check(fixed<=min(upper) and separate<=pooled,'consistency')
        rows.append(dict(method=policy,unique=len(np.unique(at)),options=len(at),
                 independent_180=int(upper[180]),independent_360=int(upper[360]),
                 fixed_n=600,required=420,possible=fixed,shortfall=420-fixed,rate=fixed/600,
                 pooled=pooled,per_side=separate,max_per_month=separate/30))
    table=pd.DataFrame(rows)
    csv(table,out)
    print(table.to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
