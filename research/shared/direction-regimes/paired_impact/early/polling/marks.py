"""Only six possible receipt offsets. Use a full 30 minute horizon at each offset."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from ...base import check, save, OLD, M
from ...independent import verify_files
from ...delivery import windows, C
from ..latency import old_items, selector_items, items, route
from ..learn import ROOT
from .inbox import HERE

LAGS = (90,150,210,270,330,390)


def first(buf,k):
    a = buf[:,k:k+10,:2]
    live = a[:,:,0]>0
    loc = a[np.arange(len(a)),live.argmax(1)]
    return np.where(live.any(1)[:,None],loc,0)


def direction(buf,reference):
    amount = reference[:,None]
    allow = (buf[:,:,4]>0)&(amount>0)
    up = allow&(buf[:,:,2]*500>=amount*501)
    dn = allow&(buf[:,:,3]*500<=amount*499)
    high,low = (np.where(x.any(1),x.argmax(1),buf.shape[1]) for x in (up,dn))
    touch = np.minimum(high,low)
    return np.where(touch<buf.shape[1],touch,-1),np.sign(low-high)


def build(old,price,extra,dest):
    verify_files(HERE,"LOCK")
    verify_files(ROOT,"MARKET")
    roster = route()
    ref = pd.read_csv(HERE/"bars.csv.gz").query("elapsed==1").set_index("t")
    rows = []
    for key,cache,reader in [("old",old,old_items),("selector",price,selector_items),
                             ("additional",extra,items)]:
        times = roster.loc[roster.source==key,"t"].to_numpy()
        previous = ref.loc[times,"previous"].to_numpy()
        buf = windows(cache,times,reader())
        for lag in LAGS:
            a,x = first(buf,lag).T
            b,y = first(buf,lag+1800).T
            pre,_ = direction(buf[:,:lag],previous)
            hit,side = direction(buf[:,lag:lag+1800],x)
            z = pd.DataFrame(dict(t=times,lag=lag,entry=x,entry_ms=a,end=y,end_ms=b,pre_sec=pre,
                                  hit_sec=hit,first_side=side))
            rows.append(z)
        del buf
    scores = pd.concat(rows).sort_values(["t","lag"],ignore_index=True)
    check(len(scores)==len(ref)*6 and scores.groupby("t").lag.nunique().eq(6).all(),"all prices")
    original = pd.read_csv(ROOT/"market/quotes.csv.gz")
    keys = ["t","lag"]
    compare = original[original.lag.isin(LAGS)].set_index(keys)[C].sort_index()
    check(len(compare)==len(ref)*3,"archived delay count")
    pd.testing.assert_frame_equal(scores.set_index(keys).loc[compare.index,C],compare,check_exact=True)
    save(scores,dest)


if __name__=="__main__":
    build(*map(Path,sys.argv[1:]))
