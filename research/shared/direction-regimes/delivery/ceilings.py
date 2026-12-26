"""Retrospective mathematical limits for subsets of three finalized alert lists. No oracle signals."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import read,ROOT,MIN
from inputs import PRIMARY
from score import save

K = 720
NEED = 504
METHODS = ['G','B0','D','Y']


def labels(frame,p):
    starts = frame.i.values[:,None]+np.arange(1,6)
    ends = starts+30
    assert np.all(frame.t==p[frame.i,0])
    prices = np.sign(p[ends,1]-p[starts,1])
    ok = (p[starts,5]>0)&(p[ends,5]>0)
    actual = np.where(ok,prices,0).astype(int)
    known = pd.read_csv(ROOT/'observed/outcomes.csv.gz')
    for d in (1,2,5):
        ref = known.loc[known.lag==d].set_index('t').loc[frame.t]
        np.testing.assert_array_equal(actual[:,d-1],ref.valid*np.sign(ref.end-ref.entry))
    return actual


def balanced(joint,only2,only5,n,quota):
    """Fixed direction, one subset. Maximize its smaller count across the two delays."""
    assert joint+only2+only5<=n and n>=quota
    both = min(joint,quota)
    return both+min(only2,only5,(quota-both)//2)


def compute(cache, out):
    all_calls = pd.read_csv(ROOT/'depth/locked/calls.csv.gz')
    assert all_calls.t.min()>=PRIMARY
    p = read(cache,'perp')
    masks = {'original':all_calls.G_act==1,'paired':(all_calls.G_act==1)&(all_calls.available==1),
             'depth':all_calls.D_act==1}
    limits,monthly,selection = [],[],[]
    for clock,mask in masks.items():
        f = all_calls[mask]
        n = len(f)
        assert n>=K and np.all(np.diff(f.t)>=60*MIN)
        actual = labels(f,p)
        months = pd.to_datetime(f.t,unit='ms',utc=True).dt.strftime('%Y-%m').values
        assert len(np.unique(months))==36
        raw = np.sign(f[METHODS].values)
        models = {'G':raw[:,:1]}
        if clock!='original':
            assert f.available.all() and (raw!=0).all()
            models.update(B0=raw[:,1:2],D=raw[:,2:3],Y=raw[:,3:4],pair=raw[:,1:3],four=raw)
        models['any'] = np.broadcast_to([-1,1],(n,2))
        for m in sorted(set(months)):
            chunk = months==m
            monthly.append(dict(clock=clock,month=m,n=chunk.sum(),shortfall=max(0,20-int(chunk.sum()))))
        for name,can in models.items():
            hits = can[:,:,None]*actual[:,None,:]>0
            success = dict(lag2=hits[:,:,1].any(1),lag5=hits[:,:,4].any(1),
                           both=(hits[:,:,1]&hits[:,:,4]).any(1),
                           every=hits.all(2).any(1))
            for condition,ok in success.items():
                total = int(ok.sum())
                best = min(total,K)
                threshold = (7*n+9)//10
                limits.append(dict(clock=clock,method=name,measure=condition,n=n,
                              possible=total,rate=total/n,full_required=threshold,
                              full_gap=max(0,threshold-total),target_n=K,best=best,
                              max_rate=best/K,gap=max(0,NEED-best),monthly_cap_70=min(n,total*10//7)/36))
            if len(can[0])!=1:
                continue
            a,b = success['lag2'],success['lag5']
            joint = int((a&b).sum())
            either = int((a|b).sum())
            left,right = int((a&~b).sum()),int((~a&b).sum())
            floor = balanced(joint,left,right,n,K)
            for lag,s in [(2,a),(5,b)]:
                available = int(s.sum())
                possible = available>=NEED
                lost = n-K
                required_failures = max(0,n-available-(K-NEED))
                selection.append(dict(clock=clock,method=name,lag=lag,n=n,correct=available,
                       already_both=joint,only2=left,only5=right,neither=n-either,remove=lost,
                       needed=NEED,can_filter=int(possible),min_kept_correct=NEED/available,
                       required_removal_errors=required_failures,min_removed_error_rate=required_failures/lost,
                       balanced_correct=floor,balanced_rate=floor/K))
    out.mkdir(exist_ok=False)
    result = save(limits,out,'ceilings')
    save(monthly,out,'monthly')
    save(selection,out,'filter')
    print(result.query('clock=="paired"').pivot(index='method',columns='measure',values='possible').to_string())


if __name__=='__main__':
    assert __debug__
    compute(*map(Path,sys.argv[1:]))
