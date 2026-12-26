"""Independently recover the two-market features where the extra contract is unavailable."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import read, MIN, START, STOP
from inputs import DAY, EARLY, CORE, PACK, cents, limits, benchmark, complete


def two_market(p,s):
    """No COIN-M input. Check status on the same UTC grid from the two available markets."""
    h,l,c=cents(p[:,[2,3,4]]).T
    grid=np.arange(60,len(p),30)
    H,L=limits(h,l,grid,60)
    ref=benchmark(H,L,grid,complete(p,grid,60))
    keep=(START+grid*MIN>=EARLY-661*DAY)&(START+grid*MIN<STOP-36*MIN)
    idx=grid[keep]
    H,L=limits(h,l,idx,10)
    valid=(H*500<=L*501)&complete(p,idx,241)&complete(s,idx-2,61)&np.isfinite(ref[keep])
    k=idx[valid]
    ref=ref[keep][valid]
    path=c[k[:,None]-1+np.arange(-240,1,15)]
    net=path[:,-1]-path[:,0]
    width=np.abs(np.diff(path)).sum(axis=1)
    state=np.where(limits(h,l,k,60)[0]/limits(h,l,k,60)[1]<=ref,2,
                   ((abs(net)*5>=width*2)&(width>0)).astype(int))
    features={'efficiency':net/np.maximum(1,width)}
    for w in [1,5,15,60,240]:
        features[f'r{w}']=(c[k-1]/c[k-1-w]-1)*1e4
    for w in [10,60,240]:
        hi,lo=limits(h,l,k,w)
        features[f'span{w}']=(hi/lo-1)*1e4
        features[f'loc{w}']=np.divide(c[k-1]-lo,hi-lo,out=np.full(len(hi),.5),where=hi!=lo)
    features['vs_quartile']=features['span60']-1e4*(ref-1)
    j=k-2
    for tag,series,end in [('u',p,k),('s',s,j)]:
        v={}
        for w in (5,15,60):
            ix=end[:,None]+np.arange(-w,0)
            v[w]=series[ix,5].sum(1)
            features[tag+'net'+str(w)]=2*(series[ix,7].sum(1)/v[w])-1
        features[tag+'vol']=12*v[5]/v[60]
    for w in [5,30]:
        features['slag'+str(w)]=1e4*(s[j-1,4]/s[j-1-w,4]-p[j-1,4]/p[j-1-w,4])
    ix=j[:,None]+np.arange(-60,0)
    gap=s[ix,4]/p[ix,4]
    features['sdisplacement']=1e4*(gap[:,-1]-gap.mean(1))
    result=pd.DataFrame(dict(t=START+k*MIN,i=k,state=state,**features))
    assert set(CORE)==set(features) and np.isfinite(result.values).all()
    return result[['t','i','state']+CORE]


if __name__=='__main__':
    assert __debug__
    cache,derived=map(Path,sys.argv[1:])
    extra=two_market(*(read(cache,k) for k in ['perp','spot']))
    grid=pd.read_csv(derived/'calendar.csv.gz')
    first=pd.read_csv(derived/'features.csv.gz',float_precision='round_trip')
    np.testing.assert_array_equal(extra.t,grid[grid.status.isin(['ready','coin'])].t)
    np.testing.assert_array_equal(extra[extra.t.isin(first.t)].values,first[extra.columns].values)
    extra.to_csv(derived/'extended.csv.gz',index=False,compression=PACK,mode='x')
    print('eligible',len(extra),'reconstructed shared rows',len(first))
