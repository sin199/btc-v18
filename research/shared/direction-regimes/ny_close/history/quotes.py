"""Reconstruct two receipt references and preserve all official minute discrepancies."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from onset_clock.quotes import price, reconstruct, FIELDS
from .calls import load_perp, START
from .sources import HERE, files
from .tape import recover
from ..design import check, verify, save, dump, M, DAY


def run(cache,parts,tape,dest):
    verify("HISTORY_QUOTE_CODE","HISTORY_TAPE")
    files(cache)
    log = pd.read_csv(tape)
    calls = pd.read_csv(HERE/"locked/calls.csv")
    t = calls.t.to_numpy()
    x = np.empty((len(t),2220,14),np.int64)
    for idx,(stamp,block) in enumerate(recover(parts,tape)):
        check(stamp==t[idx] and block.shape==(2220,14),"37 minute blocks")
        x[idx] = block
    check(idx+1==1000 and t.size==1000 and log.selected.sum()==x[:,:,7].sum(),"coverage")
    grid = load_perp(cache)
    utc = pd.to_datetime(log.date,utc=True).astype("int64").to_numpy()//1000000
    check(np.array_equal(utc.repeat(2),t//DAY*DAY),"calendar pairing")
    minutes = grid[:,6].reshape(-1,1440).sum(axis=1)[(utc-START)//DAY]
    daily = log[["date","records"]].copy()
    daily["minutes"] = minutes
    daily["difference"] = daily.records-minutes
    ix = (t-START)//M
    prev = grid[ix-1,3]
    check(np.array_equal(prev,calls.prior) and (prev>0).all(),"precondition")
    keys = (ix[:,None]+np.arange(37)).ravel()
    official = grid[keys]
    prints = reconstruct(x.reshape(-1,60,14))
    different = np.any(prints!=official,axis=1)
    delta = pd.DataFrame({"at":START+keys[different]*M})
    for name,values in (("raw",prints),("kline",official)):
        for j,field in enumerate(FIELDS):
            delta[name+"_"+field] = values[different,j]
    keep = ["t","lag","entry","entry_ms","entry_gap","end","end_ms","end_gap",
            "gap_path","pre_sec","hit_sec","first_side"]
    q = pd.concat([price(t,x,prev,k)[keep] for k in (180,360)],ignore_index=True)
    q = q.sort_values(["t","lag"],ignore_index=True)
    for field,off in (("entry",0),("end",1800)):
        elapsed = q[field+"_ms"]-q.t-1000*(q.lag+off)
        check((((q[field]>0)&elapsed.between(0,9999))|
               ((q[field]==0)&(q[field+"_ms"]==0))).all(),"delayed price")
    missing = (q.entry==0)|(q.end==0)
    quality = pd.DataFrame(dict(t=t,day_difference=daily.difference.to_numpy().repeat(2),
                   mismatches=different.reshape(-1,37).sum(1),
                   trigger=different.reshape(-1,37)[:,0].astype(int),
                   gaps=x[:,:,13].sum(1),observed=x[:,:,7].sum(1)))
    quality["missing"] = quality.t.isin(q.loc[missing,"t"]).astype(int)
    quality["flag"] = quality[["day_difference","mismatches","missing"]].ne(0).any(axis=1).astype(int)
    stats = dict(archives=len(log),records=int(log.records.sum()),selected=int(log.selected.sum()),
                 bytes=int(log.bytes.sum()),jumps=int(log.jumps.sum()),seconds=int(log.seconds.sum()),
                 minutes=len(keys),local_differences=len(delta),triggers=int(quality.trigger.sum()),
                 days_with_difference=int(daily.difference.ne(0).sum()),
                 flagged=int(quality.flag.sum()),gap_windows=int(quality.gaps.gt(0).sum()),
                 paths=len(q),unpriced=int(missing.sum()))
    dest.mkdir()
    for name,f in [("quotes.csv.gz",q),("quality.csv",quality),("differences.csv",delta),
                   ("daily.csv",daily)]:
        save(f,dest/name)
    dump(stats,dest/"facts.json")
    print(stats)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
