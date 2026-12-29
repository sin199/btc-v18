"""Absolute ceilings for the issued directions. Never use an outcome to issue another call."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,SPANS,verify,check,save
from .seconds_grade import METHODS,calls
from .seconds_source import windows
from .millis_cover import band


def limit(right,n):
    """Upper bound on selected records with hit rate >= 7/10 after hindsight deletions."""
    return np.minimum(n,right*10//7)


def by_side(up,down,n_up,n_down,minimum):
    """Same bin for both signs. Keep at least minimum observations of each."""
    a,b=limit(up,n_up),limit(down,n_down)
    return np.where((a>=minimum)&(b>=minimum),a+b,0)


def estimates(sign,exact,outer,any_ms,minimum):
    rows=[]
    stats={}
    for key,d in (("all",0),("long",1),("short",-1)):
        which=(sign==d) if d else (sign!=0)
        n=int(which.sum())
        check(n>0,"empty direction")
        required=(n*7+9)//10
        counts=exact[which].sum(0)
        wide=outer[which].sum(0)
        grid=int(exact[which].any(1).sum())
        ms=int(any_ms[which].sum())
        check((wide>=counts).all() and int(counts.max())<=grid<=ms<=n,"bounds out of order")
        stats[key]=(n,counts,wide,ms)
        rows.append(dict(group=key,n=n,need=required,common_sec=int(counts.max()),
                         common_bin_upper=int(wide.max()),per_alert_sec=grid,per_alert_ms=ms,
                         extra=ms-grid,unreachable=n-ms,shortfall=max(0,required-ms),max_rate=ms/n,
                         keep_common=int(limit(counts,n).max()),keep_bin_upper=int(limit(wide,n).max()),
                         keep_individual=int(limit(ms,n))))
    up,x,a,s=stats["long"]
    down,y,b,t=stats["short"]
    caps=dict(total=up+down,min_each=minimum,minimum_side_shortfall=sum(z["shortfall"] for z in rows[1:]),
              common_keep=int(by_side(x,y,up,down,minimum).max()),
              common_ms_upper=int(by_side(a,b,up,down,minimum).max()),
              independent_keep=int(by_side(s,t,up,down,minimum)))
    return rows,caps


def run(cache,dest):
    verify("SUBSECOND_COVER","SUBSECOND_TICKS","RECEIPT_RESULTS","RECEIPT_MARKET","TIMING_LOCK")
    times,raw=windows(cache)
    c=calls()
    frozen=pd.read_csv(HERE/"millis-cover/envelopes.csv")
    resolved=pd.read_csv(HERE/"millis-ticks/counts.csv")
    check(np.array_equal(times,c.t) and frozen.t.equals(c.t) and
          np.array_equal(frozen.t[frozen.need_ticks==1],resolved.t),"same slots")
    tape=pd.read_csv(HERE/"seconds-market/paths.csv.gz",usecols=["t","lag","entry","end"])
    check(np.array_equal(tape.t,np.repeat(times,181)) and
          np.array_equal(tape.lag,np.tile(np.arange(180,361),len(times))),"path keys")
    p=tape.entry.to_numpy().reshape(len(times),181)
    q=tape.end.to_numpy().reshape(len(times),181)
    lo,hi=band(raw[:,180:360],p)
    a,b=band(raw[:,1980:2160],q)
    upper,lower=b-lo,a-hi
    check(np.array_equal(upper.max(1),frozen.cover_max) and
          np.array_equal(lower.min(1),frozen.cover_min),"reuse fixed cover")
    possible_up=frozen.grid_max.to_numpy()>0
    possible_down=frozen.grid_min.to_numpy()<0
    possible_up[frozen.need_ticks==1]=resolved.higher_ms.to_numpy()>0
    possible_down[frozen.need_ticks==1]=resolved.lower_ms.to_numpy()>0
    groups=[]
    joint=[]
    for w in SPANS:
        for method in METHODS:
            d=np.where(c.window.eq(w),c[method],0)
            exact=(q-p)*d[:,None]>0
            possible=np.where(d>0,possible_up,possible_down)
            # This relaxes simultaneous prices within a second. Also require that the
            # sign was feasible at least once at an actual pair of millisecond boundaries.
            any_bucket=np.where(d[:,None]>0,upper>0,lower<0)&possible[:,None]
            g,z=estimates(d,exact,any_bucket,possible,100 if w=="primary" else 20)
            groups.extend(dict(window=w,method=method,**row) for row in g)
            joint.append(dict(window=w,method=method,quota=600 if w=="primary" else 120,**z))
    check(not dest.exists(),"new output")
    dest.mkdir()
    save(pd.DataFrame(groups),dest/"ceiling.csv")
    save(pd.DataFrame(joint),dest/"sides.csv")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
