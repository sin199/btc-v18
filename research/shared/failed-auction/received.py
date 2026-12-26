"""FA05. One complete extra minute before an irreversible keep/skip decision."""
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from market import MIN, ROOT, START, read


def classify(side,a,c,valid):
    assert side in (-1,1) and a>0
    if not valid:
        return 'missing'
    movement=side*(c-a)*2000
    if movement>=a:
        return 'ahead'
    if movement<=-a:
        return 'against'
    return 'inside'


def freeze(raw):
    for key in ('RECEIVED','INPUTS','LOCK'):
        subprocess.run(['sha256sum','-c','--quiet',key+'.sha256'],cwd=ROOT,check=True)
    bars=read(raw,'perp')
    prior=pd.read_csv(ROOT/'locked/decisions.csv.gz',usecols=['t','S_side','S'])
    rows=[]
    for r in prior[prior.S==1].itertuples():
        i=(r.t-START)//MIN
        assert bars[i,0]==r.t and bars[i-1,5]>0
        a=round(bars[i-1,4]*100)
        valid=bars[i,5]>0
        c=round(bars[i,4]*100) if valid else -1
        why=classify(r.S_side,a,c,valid)
        rows.append(dict(t=r.t,decided=r.t+MIN,side=r.S_side,reference=a,observed=c,
                         state=why,keep=int(why in ['against','inside'])))
    locked=pd.DataFrame(rows)
    assert (np.diff(locked.t)>=60*MIN).all()
    return locked


def edges():
    for s in [-1,1]:
        assert classify(s,8000000,8000000+s*4000,True)=='ahead'
        assert classify(s,8000000,8000000-s*4000,True)=='against'
        assert classify(s,8000000,8000000+s*3999,True)=='inside'
        assert classify(s,8000000,8000000-s*3999,True)=='inside'
        assert classify(s,8000000,-1,False)=='missing'


if __name__=='__main__':
    assert __debug__
    edges()
    lock=freeze(Path(sys.argv[1]))
    lock.to_csv(sys.argv[2],index=False,mode='x')
    print(pd.crosstab(lock.side,lock.state))
