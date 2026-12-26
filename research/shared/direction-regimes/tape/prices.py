"""After the prediction lock, rebuild public reference prices, path and carry by second."""
from pathlib import Path
import numpy as np
import pandas as pd

from market import read, START, MIN
from tape.source import ROOT
from tape.windows import fill

LAGS = (120,150,300,330)


def passage(ref,bars):
    high,low=bars[:,:,2],bars[:,:,3]
    traded=bars[:,:,0]>0
    up=traded&(high*500>=ref[:,None]*501)
    down=traded&(low*500<=ref[:,None]*499)
    hit=up|down
    at=hit.argmax(axis=1)
    i=np.arange(len(ref))
    which=up[i,at].astype(int)-down[i,at].astype(int)
    at[~hit.any(axis=1)]=-1
    return at,which


def charge(fee,mark,time,lag,entry):
    # All nominal dates are whole half-hours plus 120..330s. Neither endpoint
    # can reach settlement during its ten-second wait.
    begin=time+lag*1000
    finish=begin+30*MIN
    assert ((begin+10_000)//28_800_000==begin//28_800_000).all()
    assert ((finish+10_000)//28_800_000==finish//28_800_000).all()
    i=np.searchsorted(fee[:,0],begin,side='right')
    j=np.searchsorted(fee[:,0],finish,side='right')
    assert np.isin(j-i,[0,1]).all()
    price=np.zeros(len(time))
    event=(i!=j)
    settle=fee[i[event],0].astype('int64')
    ix=(settle-START)//MIN-1
    assert np.array_equal(mark[ix,0]+MIN,settle)
    price[event]=mark[ix,1]*fee[i[event],1]*1e6
    return j-i,np.where(entry>0,price/np.maximum(entry,1),np.nan)


def compute_quotes(raw,tape,inputs):
    t=inputs.t.to_numpy()
    prev=inputs.previous.to_numpy()
    fee,mark=read(raw,'fee'),read(raw,'mark')
    results={}
    for d in LAGS:
        ms,entry=fill(tape,d).T
        end_ms,end=fill(tape,d+1800).T
        good=(entry>0)&(end>0)
        wait=np.where(entry>0,ms-t-d*1000,-1)
        wait_end=np.where(end>0,end_ms-t-(d+1800)*1000,-1)
        assert np.all((wait>=0)&(wait<10_000)|(entry==0))
        assert np.all((wait_end>=0)&(wait_end<10_000)|(end==0))
        prior,_=passage(prev,tape[:,:d])
        start=tape[:,d:d+1800]
        delta,side=passage(entry,start)
        full=(tape[:,:d+1800,0]>=0).all(axis=1)&good
        delta[~full]=-1
        side[~full]=0
        count,cost=charge(fee,mark,t,d,entry)
        results[d]=pd.DataFrame(dict(t=t,lag=d,entry=entry,end=end,entry_ms=ms,end_ms=end_ms,
            wait_ms=wait,exit_wait_ms=wait_end,valid=good.astype(int),full=full.astype(int),
            pre_sec=prior,hit_sec=delta,side=side,events=count,carry_bp=cost))
    return results


def minute_quotes(table):
    o=pd.read_csv(ROOT/'observed/outcomes.csv.gz')
    output={}
    for lag in (120,300):
        g=o.loc[o.lag==lag//60].set_index('t').loc[table.t,['entry','end','valid']].reset_index()
        np.testing.assert_array_equal(g.t,table.t)
        output[lag]=g
    return output


def differences(t,q,prior):
    rows=[]
    counts=[]
    for lag in (120,300):
        for phase in ('entry','end'):
            ref=prior[lag][phase].values
            price=q[lag][phase].values
            diff=price-ref
            bad=~((price>0)&(ref>0))
            changed=(ref!=price)|bad
            ix=np.where(changed)[0]
            rows.extend(dict(t=t[i],lag=lag,phase=phase,minute=ref[i],first=price[i]) for i in ix)
            counts.append(dict(lag=lag,phase=phase,n=len(price),changed=len(ix),incomplete=bad.sum(),
                           max_abs_cents=np.max(np.abs(diff[~bad]),initial=0)))
    return pd.DataFrame(counts),pd.DataFrame(rows,columns=['t','lag','phase','minute','first'])


def waits(q):
    rows=[]
    for lag,o in q.items():
        for c in ('wait_ms','exit_wait_ms'):
            observed=o.loc[o[c]>=0,c]
            rows.append(dict(lag=lag,ref=c,n=len(o),available=len(observed),
                        median_ms=observed.median(),p95_ms=observed.quantile(.95),
                        max_ms=observed.max(),under1s=(observed<1000).sum()))
    return pd.DataFrame(rows)
