"""Common candidate clock. Only pre-decision inputs are available here."""
import numpy as np
import pandas as pd
from .source import M, START, check

CLOCKS = ("K", "V", "C")
COLUMNS = ["r1","r5","r15","r60","f1","f5","f15","loc11","loc60","span60",
           "sf5","sf15","lag5","basis","volume","prints","interaction"]
SIMPLE = ["long","short","last","fade1","move15","fade15","flow5","counter5"]


def prior_sum(x, i, length):
    cs = np.r_[np.int64(0),np.cumsum(x, dtype=np.int64)]
    return cs[i]-cs[i-length]


def finish_sum(x, i, length):
    return prior_sum(x, i+1, length)


def shock(x, i):
    active = 30*x[i] >= 2*prior_sum(x,i,30)
    last = 30*x[i-1] >= 2*prior_sum(x,i-1,30)
    return active & ~last


def candidate(p,s):
    check(p.shape==s.shape and p.shape[1]==7,"paired markets")
    # Earliest aligned spot history begins 62 minutes before T.
    i = np.arange(62,len(p))
    complete = (finish_sum(p[:,4]<=0,i,61)==0) & (finish_sum(s[:,4]<=0,i-2,61)==0)
    hi = pd.Series(p[:,1]).rolling(11).max().to_numpy()[i]
    lo = pd.Series(p[:,2]).rolling(11).min().to_numpy()[i]
    quiet = hi*500 <= lo*501
    keep = complete & quiet
    n = i[keep]
    a = shock(p[:,6],n)
    b = shock(p[:,4],n)
    c = ((n+1)%5)==0
    on = a|b|c
    d = pd.DataFrame(dict(i=n[on],t=START+n[on]*M,K=a[on],V=b[on],C=c[on]))
    stats = dict(total=len(p),warmup=62,incomplete=int((~complete).sum()),
                 quiet_and_complete=len(n),union=len(d),by_clock={k:int(d[k].sum()) for k in CLOCKS})
    return d,stats


def matrix(p, s, i):
    def flow(x, idx, length):
        v = finish_sum(x[:,4],idx,length)
        b = finish_sum(x[:,5],idx,length)
        check(np.all((v>0) & (b>=0) & (b<=v)), "net volume")
        return (2*b-v)/v

    def bp(x, idx, length):
        before = x[idx-length,3]
        return (x[idx,3]-before)*10000/before

    def lratio(x):
        return np.log1p(30*x[i]/prior_sum(x,i,30))

    out = []
    for w in (1,5,15,60):
        out.append(bp(p,i,w))
    for w in (1,5,15):
        out.append(flow(p,i,w))
    for w in (11,60):
        hi = pd.Series(p[:,1]).rolling(w).max().to_numpy()[i]
        lo = pd.Series(p[:,2]).rolling(w).min().to_numpy()[i]
        out.append(np.divide(p[i,3]-lo,hi-lo,out=np.full(len(i),.5),where=hi>lo))
    out.append(10000*(hi-lo)/lo)
    z = i-2
    for w in (5,15):
        out.append(flow(s,z,w))
    out.append(bp(s,z,5)-bp(p,z,5))
    # T-61..T-2 for both assets. The perpetual month archive has a close at
    # every minute. Its T-61 close is used for the ratio, not its volume.
    check((p[:,3]>0).all(), "perp close")
    ratios = s[:,3]/p[:,3]
    w = np.lib.stride_tricks.sliding_window_view(ratios,60)
    avg = np.concatenate([w[ix-59].mean(axis=1) for ix in np.array_split(z,16)])
    out.append(10000*(ratios[z]/avg-1))
    v,c = lratio(p[:,4]),lratio(p[:,6])
    out.extend([v,c,(c-v)*out[4]])
    result = np.column_stack(out)
    check(result.shape==(len(i),len(COLUMNS)) and np.isfinite(result).all(),"feature matrix")
    return result


def simple(x):
    r1,r15,f5 = np.sign(x[:,[0,2,5]]).astype(int).T
    return np.column_stack([np.ones(len(x),int),-np.ones(len(x),int),r1,-r1,r15,-r15,f5,-f5])
