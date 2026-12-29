"""Enclose all subsecond prices with tick evidence. Keep original signs and signed integer cents."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,verify,check,save,dump
from .seconds_source import windows
from .seconds import GRID


def band(sec,quote):
    """For each [s,s+1), cover remaining prints in s and the first one past s.
    The rightmost observation is a singleton. An unavailable price never earns a hit.
    """
    check(sec.shape[1]+1==quote.shape[1] and (quote>0).all(),"need valid anchors")
    valid=sec[:,:,7]>0
    lower=np.where(valid,np.minimum(sec[:,:,3],quote[:,1:]),quote[:,1:])
    upper=np.where(valid,np.maximum(sec[:,:,2],quote[:,1:]),quote[:,1:])
    check(((lower<=quote[:,:-1])&(upper>=quote[:,:-1])).all(),"observations in bands")
    return (np.column_stack([x,quote[:,-1]]) for x in (lower,upper))


def envelope(raw,entry,end):
    emin,emax=band(raw[:,180:360],entry)
    qmin,qmax=band(raw[:,1980:2160],end)
    observed=end-entry
    return dict(grid_min=observed.min(1),grid_max=observed.max(1),
                cover_min=(qmin-emax).min(1),cover_max=(qmax-emin).max(1))


def unresolved(table):
    return ((table.grid_min>=0)&(table.cover_min<0))|((table.grid_max<=0)&(table.cover_max>0))


def run(cache,dest):
    verify("SUBSECOND_DESIGN","RECEIPT_MARKET","RECEIPT_CHECKS")
    t,raw=windows(cache)
    g=pd.read_csv(HERE/"seconds-market/paths.csv.gz",usecols=["t","lag","entry","end","priced"])
    check(np.array_equal(g.t,np.repeat(t,len(GRID))) and np.array_equal(g.lag,np.tile(GRID,len(t)))
          and g.priced.eq(1).all(),"full grid")
    data=envelope(raw,g.entry.to_numpy().reshape(len(t),-1),g.end.to_numpy().reshape(len(t),-1))
    table=pd.DataFrame(dict(t=t,**data))
    check((table.cover_min<=table.grid_min).all() and (table.cover_max>=table.grid_max).all(),"enclosure")
    table["need_ticks"]=unresolved(table).astype(int)
    flags=dict(n=len(t),receipts=len(t)*180001,unresolved=int(table.need_ticks.sum()))
    check(not dest.exists(),"new output")
    dest.mkdir()
    save(table,dest/"envelopes.csv")
    dump(flags,dest/"coverage.json")
    print(flags)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
