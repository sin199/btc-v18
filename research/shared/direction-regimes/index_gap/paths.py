"""Construct the signed-independent replay before scoring. Compare minute bars on all candidates."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import M,START,OLD,HERE,LAGS,MAIN,previous,check,inputs,dump,save,verify


def first(p,j,size,px):
    side=0
    for k in range(size):
        high,low=map(int,p[j+k,1:3])
        up=(high-px)*500>=px
        down=(px-low)*500>=px
        if up or down:
            return k,int(up)-int(down)
    return -1,side


def minute_comparison(p,rows):
    out=[]
    for r in rows.itertuples():
        start=(r.t-START)//M
        arrival=start+r.lag//60
        op=int(p[arrival,0])
        end=int(p[arrival+30,0])
        prior=int(p[start-1,3])
        check(r.prior_close==prior,"wrong anchor")
        pre,_=first(p,start,r.lag//60,prior)
        hit,side=first(p,arrival,30,op)
        out.append(dict(t=r.t,lag=r.lag,open_min=op,end_min=end,pre_min=pre,touch_min=hit,
                        side_min=side,price_diff=int(op!=r.entry or end!=r.end),
                        pre_diff=int(pre!=r.pre_sec//60),hit_diff=int(hit!=r.hit_sec//60),
                        side_diff=int(side!=r.first_side),tie_min=int(side==0 and hit>=0)))
    return pd.DataFrame(out)


def load_paths():
    verify("LOCK","PREDICT_CHECK")
    previous("market/quotes.csv.gz","market/quality.csv.gz","settlements.csv")
    pool=pd.read_csv(HERE/"locked/calls.csv")[["window","t"]]
    q=pd.read_csv(OLD/"market/quotes.csv.gz")
    attrs=pd.read_csv(OLD/"market/quality.csv.gz")
    z=pool.merge(attrs,on="t",validate="1:1").merge(q,on="t",validate="1:m")
    z=z.sort_values(["t","lag"],ignore_index=True)
    check(len(z)==len(pool)*len(LAGS) and set(z.lag)==set(LAGS) and
          not z.duplicated(["t","lag"]).any(),"path set")
    return z


def run(folder,dest):
    p,_=inputs(folder)
    z=load_paths()
    excluded=outside=checks=0
    for name,delay in (("entry",0),("end",30*M)):
        time=z.t+z.lag*1000+delay
        ii=((time-START)//M).to_numpy()
        for suffix in ("","_buy","_sell"):
            key=name+suffix
            px,stamp=z[key],z[key+"_ms"]
            ok=px>0
            check((ok==(stamp!=0)).all() and (stamp[ok]-time[ok]).between(0,9999).all(),key)
            outside+=int((ok & ((px<p[ii,2])|(px>p[ii,1]))).sum())
            excluded+=int((~ok).sum())
            checks+=len(z)
    check(((z.entry>0)&(z.end>0)).all(),"no missing reference prices expected")
    pairs=z[z.lag.isin(MAIN)].copy()
    audit=minute_comparison(p,pairs)
    cols=["price_diff","pre_diff","hit_diff","side_diff","tie_min"]
    facts=dict(times=int(z.t.nunique()),quotes=len(z),primary_delay_pairs=len(pairs),
               flagged=int(pairs.drop_duplicates("t").flag.sum()),
               mismatch_times=int((pairs.drop_duplicates("t").mismatches>0).sum()),
               price_checks=checks,unavailable_aggressive=excluded,outside_minute=outside,
               **{k:int(audit[k].sum()) for k in cols})
    dest.mkdir()
    save(audit,dest/"minutes.csv.gz")
    save(audit[audit[cols].any(axis=1)],dest/"differences.csv")
    dump(facts,dest/"facts.json")
    print(facts)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
