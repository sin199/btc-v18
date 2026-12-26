"""Freeze one time-causal pass over the original issued alerts. No prices or labels."""
from bisect import bisect_left, insort
from collections import deque
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
DAY=86400000
START=pd.Timestamp("2024-06-01",tz="UTC").value//10**6
END=pd.Timestamp("2026-12-01",tz="UTC").value//10**6


def decisions(times,scores):
    """Retain all prior issued observations in the trailing half-open interval."""
    pending,ordered=deque(),[]
    for t,x in zip(times,scores,strict=True):
        while pending and pending[0][0]<t-180*DAY:
            _,old=pending.popleft()
            pos=bisect_left(ordered,old)
            assert ordered[pos]==old
            ordered.pop(pos)
        n=len(ordered)
        count=n-bisect_left(ordered,x)
        if t>=START:
            yield t,x,n,count,int(count<60)
        pending.append((t,x))
        insort(ordered,x)


def make():
    for stage in ('BUDGET','LOCK'):
        subprocess.run(['sha256sum','-c','--quiet',stage+'.sha256'],cwd=ROOT,check=True)
    f=pd.read_csv(ROOT/'locked/decisions.csv.gz',float_precision='round_trip')
    assert f.t.is_monotonic_increasing and f.t.is_unique and f.t.max()<END
    rows=[]
    for rule in 'PFS':
        for side,field in [(1,'long'),(-1,'short')]:
            z=f[(f[rule]==1)&(f[rule+'_side']==side)]
            times=z.t.to_numpy()
            scores=z[rule+'_'+field].to_numpy()
            assert np.isfinite(scores).all()
            for t,x,n,count,keep in decisions(times,scores):
                # Independent direct count, including ties and the exact left endpoint.
                history=(times<t)&(times>=t-180*DAY)
                assert n==history.sum() and count==(history&(scores>=x)).sum()
                rows.append(dict(rule=rule,t=t,side=side,score=x,history_n=n,no_lower_count=count,kept=keep))
    g=pd.DataFrame(rows).sort_values(['rule','t'])
    assert not g.duplicated(['rule','t']).any()
    for rule in 'PFS':
        np.testing.assert_array_equal(g.loc[g.rule==rule,'t'],f.loc[(f.t>=START)&(f[rule]==1),'t'])
    return g


def edges():
    times=np.r_[START-180*DAY+np.arange(60),START,START+1,START+2]
    scores=np.r_[np.full(60,.5),.5,.5,.6]
    assert [r[2:] for r in decisions(times,scores)]==[(60,60,0),(60,60,0),(60,0,1)]
    # Changing the last reading cannot change earlier membership.
    scores[-1]=.4
    assert [r[-1] for r in decisions(times,scores)]==[0,0,0]


if __name__=='__main__':
    assert __debug__
    edges()
    g=make()
    g.to_csv(sys.argv[1],mode='x',index=False)
    print(g.groupby(['rule','side']).kept.agg(['size','sum']))
