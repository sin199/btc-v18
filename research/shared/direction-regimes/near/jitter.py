"""Check whether changing the entry alone or shifting the entire evaluation moves the result."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import HERE,check
from near.inputs import csv
from near.policies import contexts,groups
from near.predict import protect

DELAY=np.arange(180,361)


def matrix(df):
    t=np.sort(df.t.unique())
    check(len(df)==181*len(t),'grid size')
    check(np.array_equal(df.t,np.repeat(t,len(DELAY))) and
          np.array_equal(df.lag,np.tile(DELAY,len(t))),'grid ordering')
    return t,df.entry.to_numpy().reshape(-1,181),df.end.to_numpy().reshape(-1,181)


def measure(t,start,end,side):
    check(len(t)==len(start)==len(end)==len(side) and start.shape==end.shape and start.shape[1]==181,'panel')
    check(np.isin(side,[-1,0,1]).all(),'direction')
    for k,a,b in [('rolling',start,end),('same_end',start,end[:,[0]])]:
        complete=(a>0)&(b>0)&(side[:,None]!=0)
        right=complete&((b-a)*side[:,None]>0)
        all_good=right.all(1)
        any_good=right.any(1)
        any_bad=(~right&complete).any(1)
        all_bad=(~right&complete).all(1)
        mixed=any_good&any_bad
        missing=(~complete).sum(1)
        middle=right[:,0]&right[:,-1]&any_bad
        from_good=right[:,0]&any_bad
        from_bad=complete[:,0]&~right[:,0]&any_good
        rows=pd.DataFrame(dict(t=t,side=side,correct=right.sum(1),missing=missing,
                             first=right[:,0]*1,last=right[:,-1]*1,always=all_good*1,
                             never=all_bad*1,mixed=mixed*1,hidden=middle*1,
                             gained=from_bad*1,lost=from_good*1))
        yield k,rows,right,complete


def run(target):
    protect('PRICES','PREDICTIONS')
    target.mkdir()
    a,start,end=matrix(pd.read_csv(HERE/'market/all_seconds.csv.gz'))
    summary,detail,trace=[],[],[]
    for name,f in contexts():
        p=np.searchsorted(a,f.t.to_numpy())
        check(np.array_equal(a[p],f.t),'clock')
        for scope,keep,arms in groups(name,f):
            if not keep.any():
                continue
            for key,s in arms.items():
                if name=='offset' and scope.startswith('own_') and not (
                    key==scope[4:] or (scope=='own_P_all' and key=='P')):
                    continue
                if key not in ('P','N','C','H','Y','G','A','B','clean','today','two','direct','inv_move15'):
                    continue
                idx=p[keep]
                for method,rows,right,valid in measure(a[idx],start[idx],end[idx],s[keep]):
                    tags=dict(clock=name,scope=scope,model=key,path=method)
                    detail.append(rows.assign(**tags))
                    trace.append(pd.DataFrame(dict(**tags,lag=DELAY,n=len(idx),
                                                right=right.sum(0),missing=(~valid).sum(0))))
                    for side in [0,1,-1]:
                        m=rows.side==side if side else np.ones(len(idx),bool)
                        if not m.sum():
                            continue
                        sums=rows.loc[m].drop(columns=['t','side']).sum().to_dict()
                        summary.append(dict(**tags,side=side,n=int(m.sum()),**sums,
                                            rate=float(right[m].mean()),incomplete=int((rows.missing[m]>0).sum()),
                                            min_right=right[m].sum(0).min(),max_right=right[m].sum(0).max()))
    s=pd.DataFrame(summary)
    csv(s,target/'summary.csv')
    csv(pd.concat(detail,ignore_index=True),target/'rows.csv.gz')
    csv(pd.concat(trace,ignore_index=True),target/'trace.csv.gz')
    print(s[(s.scope=='primary')&(s.model=='N')&(s.side==0)][
        ['clock','path','n','always','never','mixed','incomplete','rate']].to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
