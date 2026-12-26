"""Post-lock outcomes only. Common time and price observations, independent of the chosen side."""
from pathlib import Path
import sys
import hashlib

import numpy as np
import pandas as pd

from forecast import PACK, cents
from market import START, MIN, ROOT, read
from prepare import TEST

# Published with FA06. Each row is a market opportunity, not an alert.
WAVES='d4abd22e98f25bb122050da2c2dca26f158c7bd18d78d62483407301f7144203'


def race(up,down):
    any_side=up|down
    j=any_side.argmax(axis=1)
    row=np.arange(len(j))
    first=np.where(any_side.any(1),j,-1)
    direction=np.where(up[row,j],1,0)-np.where(down[row,j],1,0)
    return first,direction


def path(x,hi,lo):
    return race((hi-x[:,None])*500>=x[:,None],(x[:,None]-lo)*500>=x[:,None])


def waves(op,hi,lo,active):
    candidates=[]
    for batch in np.array_split(np.arange((TEST-START)//MIN,len(op)-30,5),50):
        ix=batch[:,None]+np.arange(30)
        first,side=path(op[batch],hi[ix],lo[ix])
        good=(first>=5)&(side!=0)&active[ix].all(1)&active[batch+30]
        good &= side*(op[batch+30]-op[batch])*500 >= op[batch]
        candidates.extend(zip((batch+first)[good].tolist(),batch[good].tolist(),side[good].tolist()))
    free=0
    rows=[]
    for hit,anchor,side in sorted(candidates):
        if hit>=free:
            rows.append([START+anchor*MIN,side,START+hit*MIN])
            free=hit+60
    return pd.DataFrame(rows,columns=['anchor','side','touch'])


def price(b,p,mark,fee):
    op,hi,lo=cents(p[:,1:4]).T
    active=p[:,5]>0
    k=b.i.to_numpy()
    a,H,L,c=[b[col].to_numpy() for col in ('a','H','L','close')]
    assert (b.t==p[k,0]).all() and (c==cents(p[k-1,4])).all()
    settlements=fee[1:,0]
    assert np.array_equal(settlements,mark[480::480,0])
    fund=np.r_[mark[479:-1:480,1]*fee[1:,1],0.]
    out=[]
    for delay in (1,2,5):
        at=k+delay
        end=at+30
        x=op[at]
        y=op[end]
        pre=k[:,None]+np.arange(delay)
        per=at[:,None]+np.arange(30)
        ok=active[at]&active[end]
        continuous=active[pre].all(1)&active[per].all(1)&ok
        touch=lambda ix: np.where(a[:,None]==1,hi[ix]>=H[:,None],lo[ix]<=L[:,None])
        crossed=touch(pre).any(1)
        raced=path(c,hi[pre],lo[pre])[0]>=0
        steps=touch(per)
        border=np.where(steps.any(1),steps.argmax(1),-1)
        first,way=path(x,hi[per],lo[per])
        l=np.searchsorted(settlements,p[at,0],side='right')
        r=np.searchsorted(settlements,p[end,0],side='right')
        assert np.isin(r-l,[0,1]).all()
        paid=np.where(l==r,0.,1e6*fund[l]/x)
        out.append(pd.DataFrame(dict(t=b.t,delay=delay,entry=np.where(active[at],x,0),
                         end=np.where(active[end],y,0),ok=ok.astype(int),whole=continuous.astype(int),
                         touched_before=crossed.astype(int),moved_before=raced.astype(int),
                         level_minute=border,first_minute=first,first_side=way,
                         settlement=(r-l),fund_bp=paid)))
    return pd.concat(out,ignore_index=True),waves(op,hi,lo,active)


def run(cache,out):
    assert __debug__
    frozen=pd.read_csv(ROOT/'calls.csv.gz')
    b=frozen[frozen.t>=TEST].reset_index(drop=True)
    data,market=price(b,*(read(cache/'raw',tag) for tag in ('perp','mark','fee')))
    out.mkdir(exist_ok=False)
    market.to_csv(out/'waves.csv',index=False)
    assert hashlib.sha256((out/'waves.csv').read_bytes()).hexdigest()==WAVES
    data.to_csv(out/'outcomes.csv.gz',index=False,compression=PACK)
    print('delivery windows',len(data),'market waves',len(market))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
