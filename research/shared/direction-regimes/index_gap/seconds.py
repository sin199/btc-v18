"""Observations over all possible integer seconds from two to five minutes after the decision."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,OLD,check,previous,verify,save,dump
from .grade import costs
from .seconds_source import windows

GRID=np.arange(180,361)
W=1800
CASH=("gross","funding","net","stress")


def extremes(values):
    """Return the index of the first True entry. W means no touch within this path."""
    return np.where(values.any(axis=2),values.argmax(axis=2),W)


def references(x,offset):
    n=len(x)
    width=len(GRID)
    section=x[:,int(GRID[0])+offset:int(GRID[-1])+offset+10,:2]
    pos=np.arange(width+9)
    nxt=np.minimum.accumulate(np.where(section[:,:,0]>0,pos,width+9)[:,::-1],axis=1)[:,::-1][:,:width]
    valid=nxt<pos[:width]+10
    rows=section[np.arange(n)[:,None],np.where(valid,nxt,0)]
    return np.where(valid,rows[:,:,0],0),np.where(valid,rows[:,:,1],0)


def signs(x,prior,entry):
    """Find two separate crossing times. Compare them only after calculating both."""
    check(len(x)==len(prior)==len(entry) and (prior>0).all(),"anchor availability")
    hi=x[:,:,2]*500
    lo=np.where(x[:,:,7]>0,x[:,:,3]*500,10**15)
    before=(hi[:,:360]>=prior[:,None]*501)|(lo[:,:360]<=prior[:,None]*499)
    earliest=np.where(before.any(1),before.argmax(1),360)
    pre=np.where(earliest[:,None]<GRID,earliest[:,None],-1)
    at=np.full_like(pre,-1)
    direction=np.zeros_like(pre)
    def slide(a):
        return np.lib.stride_tricks.sliding_window_view(a[:,180:360+W],W,axis=1)
    for i in range(0,len(x),24):
        sub=slice(i,i+24)
        p=entry[sub,:,None]
        up=extremes(slide(hi[sub])>=501*p)
        down=extremes(slide(lo[sub])<=499*p)
        first=np.minimum(up,down)
        observed=(first<W)&(entry[sub]>0)
        at[sub]=np.where(observed,first,-1)
        direction[sub]=np.where(observed,np.sign(down-up),0)
    return pre,at,direction


def four_quotes(z):
    q=pd.read_csv(OLD/"market/quotes.csv.gz")
    q=q[q.t.isin(z.t)&q.lag.isin(GRID)]
    keys=["t","lag"]
    ref=q.set_index(keys,verify_integrity=True).sort_index()
    used=z[z.lag.isin([180,210,270,360])].set_index(keys,verify_integrity=True).sort_index()
    fields=["entry_ms","entry","end_ms","end","pre_sec","hit_sec","first_side"]
    pd.testing.assert_frame_equal(used[fields],ref[fields],check_exact=True)
    return len(ref)


def run(cache,dest):
    verify("LOCK","RECEIPT_DESIGN","RECEIPT_DAYS")
    previous("market/quality.csv.gz","market/quotes.csv.gz","settlements.csv")
    t,x=windows(cache)
    anchors=pd.read_csv(OLD/"market/quality.csv.gz").set_index("t").loc[t,"prior_close"].to_numpy()
    a,p=references(x,0)
    b,q=references(x,W)
    pre,h,d=signs(x,anchors,p)
    z=pd.DataFrame(dict(t=np.repeat(t,len(GRID)),lag=np.tile(GRID,len(t)),entry_ms=a.ravel(),
                        entry=p.ravel(),end_ms=b.ravel(),end=q.ravel(),pre_sec=pre.ravel(),
                        hit_sec=h.ravel(),first_side=d.ravel()))
    count=four_quotes(z)
    fees=pd.read_csv(OLD/"settlements.csv")
    for s,side in (("long",1),("short",-1)):
        v=costs(p.ravel(),q.ravel(),a.ravel(),b.ravel(),np.full(len(z),side),fees)
        z["priced"]=v["priced"].astype(int)
        z["charged"]=v["charged"].astype(int)
        for k in CASH:
            z[s+"_"+k]=v[k]
    check(count==len(t)*4 and not dest.exists(),"new output, four comparison lags")
    daily=pd.read_csv(HERE/"seconds-days.csv")
    facts=dict(slots=len(t),grid=len(GRID),paths=len(z),priced=int(z.priced.sum()),checked_rows=count,
               days=len(daily),bytes=int(daily.bytes.sum()),public_rows=int(daily.records.sum()),
               day_schedule_seconds=int(daily.seconds.sum()),used_seconds=int(x.shape[0]*x.shape[1]),
               used_trades=int(x[:,:,7].sum()),seconds_with_gap=int((x[:,:,13]>0).sum()),
               charged=int(z.charged.sum()),ties=int(((z.hit_sec!=-1)&(z.first_side==0)).sum()))
    dest.mkdir()
    save(z,dest/"paths.csv.gz")
    dump(facts,dest/"facts.json")
    print(facts)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
