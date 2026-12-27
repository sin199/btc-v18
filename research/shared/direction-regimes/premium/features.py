"""Causal price, aggressor and premium features. No trade paths or evaluation inputs."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .files import (BEGIN, START, END, EDGES, MIN, DAY, check, dense, csv,
                    require_files)
from near.price.inputs import share

PRICE = ['move15','flow15','move1','flow1']
EXTRA = ['a','b','c']


def pressure(premium, i, imbalance):
    """Only use [i - 60, i) in the premium series. Unit of the stored index is 1e-8."""
    check(i.min()>=60 and i.max()<=len(premium),'premium bounds')
    w=premium[i[:,None]+np.arange(-60,0)] / 10000.0
    short=w[:,-5:].mean(axis=1)
    a=w[:,-1]-short
    b=short-w.mean(axis=1)
    c=np.clip(b/(1+w.std(axis=1)), -3, 3)*np.abs(imbalance)
    result=np.column_stack([a,b,c])
    result[~np.isfinite(w).all(axis=1)]=np.nan
    return result


def make(k,p,t):
    i=(t-START)//MIN
    check((t%MIN==0).all() and np.min(i)>=65 and np.max(i)<len(k),'clock bounds')
    prev=k[i[:,None]+np.arange(-15,0)]
    curr=k[i]
    close=prev[:,-1,3]
    quiet=prev[:,-10:,1].max(1)*500 <= prev[:,-10:,2].min(1)*501
    alive=(prev[:,:,4]>0).all(1)&(curr[:,4]>0)
    flow=share(prev[:,:,4:6].sum(1))
    df=pd.DataFrame(dict(t=t,prior_close=close,quiet=quiet.astype(int),before=alive.astype(int),
                        move15=10000*(close/prev[:,0,0]-1),flow15=flow,
                        move1=10000*(curr[:,3]/curr[:,0]-1),flow1=share(curr[:,4:6])))
    for minutes,prefix in [(0,''),(5,'late_')]:
        df[[prefix+c for c in EXTRA]]=pressure(p,i-minutes,flow)
    return df


def train_labels(df,k,start):
    a=int((pd.Timestamp(start,unit='ms',tz='UTC')-pd.DateOffset(months=4)).value//10**6)
    keep=(df.t>=a)&(df.t+37*MIN<=start-DAY)&(df.quiet==1)&(df.before==1)
    t=df.loc[keep,'t'].to_numpy()
    j=(t[:,None]-START)//MIN+np.array([1,3,6,33,36])
    ok=(k[j,4]>0).all(axis=1)
    px=k[j[:,1:],0]
    change=px[:,2:]-px[:,:2]
    check(np.all(t[ok]+37*MIN<=start-DAY),'label overlap')
    return pd.DataFrame(dict(block=start,t=t[ok],up=(change[ok]>0).all(1)*1,
                             down=(change[ok]<0).all(1)*1))


def build(cache,out):
    require_files('PLAN','SOURCE')
    out.mkdir()
    k,p,m=dense(cache)
    t=np.arange(BEGIN+7*MIN,END-37*MIN+1,15*MIN)
    f=make(k,p,t)
    y=pd.concat([train_labels(f,k,b) for b in EDGES[:-1]],ignore_index=True)
    check(y.t.is_unique and (y.up+y.down<=1).all(),'labels')
    for name,df in [('rows.csv.gz',f),('labels.csv.gz',y),('coverage.csv',m)]:
        csv(df,out/name)
    print('rows',len(f),'no premium',int(f.b.isna().sum()),'no lagged',int(f.late_b.isna().sum()))
    print('training',y.groupby('block').size().tolist())


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
