"""Build a dense, offline-verifiable grid of first public trades. No market data goes into matching."""
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from onset_clock.source import load
from .base import HERE,OLD,START,END,M,DAY,SPANS,MAIN,verify,previous,check,digest,save,dump

ORIGIN=SPANS["primary"][0]
SIZE=(END-ORIGIN)//M
OFFSETS=("entry","end")


def rows_from_days(cache,manifest):
    out=np.zeros((SIZE,3),dtype="<i8")
    for i,row in enumerate(manifest.itertuples(index=False)):
        start=ORIGIN+i*DAY
        check(pd.Timestamp(start,unit="ms").date().isoformat()==row.date,"daily order")
        data=np.load(cache/(row.date+".npy"),allow_pickle=False)
        check(data.dtype==np.dtype("<i8") and data.shape==(1440,3) and
              sha256(data.tobytes()).hexdigest()==row.verified and data[:,2].sum()==row.records,
              "minute hash or count")
        out[i*1440:i*1440+1440]=data
    return out


def compact(m):
    n=len(m)
    empty=m[:,2]==0
    first=m[:,0]
    delay=np.where(empty,M,first-(ORIGIN+np.arange(n)*M))
    check((m[empty]==0).all() and (m[~empty]>0).all() and
          ((delay>=0)&(delay<=M)).all() and np.array_equal(delay==M,empty) and
          m[:,1:].max()<2**32,"bad minute")
    return dict(delay=delay.astype("<u2"),price=m[:,1].astype("<u4"),count=m[:,2].astype("<u4"))


def pull(grid,stamp):
    position=(stamp-ORIGIN)//M
    check((stamp%M==0).all() and position.min()>=0 and position.max()<len(grid["delay"]),"UTC minute")
    delay=grid["delay"][position]
    usable=delay<10000
    return np.where(usable,stamp+delay,0),np.where(usable,grid["price"][position],0).astype(np.int64)


def crosscheck(grid):
    q=pd.read_csv(OLD/"market/quotes.csv.gz")
    q=q[q.lag.isin(MAIN)].copy()
    check(len(q)==5862 and not q.duplicated(["t","lag"]).any(),"old quote keys")
    for k,add in zip(OFFSETS,[0,30*M],strict=True):
        stamp=(q.t+1000*q.lag+add).to_numpy()
        a,p=pull(grid,stamp)
        q[k+"_new"]=p
        q[k+"_new_ms"]=a
        q[k+"_different"]=(q[k+"_ms"]!=a)|(q[k]!=p)
    delta=q[q.entry_different|q.end_different]
    return len(q),delta


def run(folder,cache,dest):
    verify("PAIR_LOCK","PAIR_DAYS","PAIR_ASSIGNMENT_AUDIT")
    previous("months.json","market/quotes.csv.gz","tape.csv")
    check(not dest.exists() and digest(folder/"source.json")==digest(OLD/"months.json"),"source/destination")
    locked=pd.read_csv(HERE/"rank-lock/days.csv")
    meta=pd.read_csv(HERE/"rank-days.csv")
    check(len(meta)==1096 and meta[["date","sha256"]].equals(locked[["date","sha256"]]),"registry")
    prior=pd.read_csv(OLD/"tape.csv")
    same=prior.merge(meta,on="date",validate="1:1")
    check(len(same)==len(prior) and all(same[k+"_x"].equals(same[k+"_y"]) for k in ["sha256","bytes","records"])
          and same.jumps.equals(same.gaps),"earlier daily audit")
    m=rows_from_days(cache,meta)
    fields=compact(m)
    raw=load(folder,"perp.npy")
    bars=raw[(ORIGIN-START)//M:]
    check(len(bars)==len(m),"minute alignment")
    prices=bars[:,0]
    counts=bars[:,6]
    mismatch=(m[:,1]!=prices)&((m[:,2]>0)|(counts>0))
    disagreement=m[:,2]!=counts
    flag=mismatch|disagreement
    fields["suspect"]=flag.astype("u1")
    changes=np.flatnonzero(flag)
    exceptions=pd.DataFrame(dict(minute_ms=ORIGIN+changes*M,trade_open=m[changes,1],candle_open=prices[changes],
        trade_count=m[changes,2],candle_count=counts[changes]))
    quality=meta[["date","records","minutes"]].copy()
    quality["candle_trades"]=counts.reshape(-1,1440).sum(1)
    quality["different_count"]=disagreement.reshape(-1,1440).sum(1)
    quality["different_price"]=mismatch.reshape(-1,1440).sum(1)
    quality["unusable"]=(fields["delay"]>=10000).reshape(-1,1440).sum(1)
    check((quality.minutes.to_numpy()==(m[:,2]>0).reshape(-1,1440).sum(1)).all(),"coverage totals")
    checked,delta=crosscheck(fields)
    roster=pd.read_csv(HERE/"rank-lock/decisions.csv.gz")
    i=(roster.t.to_numpy()-START)//M
    check((raw[i,3]>0).all() and (raw[i-60,3]>0).all(),"comparison prices")
    benchmark=np.sign(raw[i-60,3]-raw[i,3])
    ref=roster[["t"]].assign(fade60=benchmark)
    known=pd.read_csv(HERE/"locked/calls.csv")[["t","fade60"]]
    check(ref[roster.merged.eq(1)].reset_index(drop=True).equals(known),"old benchmark reproduction")
    dest.mkdir()
    np.savez_compressed(dest/"first.npz",**fields)
    save(quality,dest/"days.csv")
    save(exceptions,dest/"exceptions.csv")
    save(delta,dest/"old-differences.csv")
    save(ref,dest/"baseline.csv.gz")
    facts=dict(first_ms=ORIGIN,exclusive_end_ms=END,minutes=len(m),archives=len(meta),bytes=int(meta.bytes.sum()),
               trades=int(meta.records.sum()),empty=int(np.sum(m[:,2]==0)),late=int(np.sum(
               (fields["delay"]>=10000)&(fields["delay"]<M))),different_price=int(mismatch.sum()),
               different_count=int(disagreement.sum()),flagged_minutes=len(changes),
               days_with_count_difference=int((quality.records!=quality.candle_trades).sum()),
               checked_rg19=checked,disagree_rg19=len(delta),raw_hashes_checked=len(same),
               comparison_rows=len(ref),matched_previous_directions=len(known))
    dump(facts,dest/"facts.json")
    print(facts)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
