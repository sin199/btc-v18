"""Rebuild only the predeclared 37-minute paths. Never read a forecast sign here."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from market import utc
from premium.tape import read, seconds
from onset_clock.quotes import price, reconcile, WIDTH
from spot.prints.quote import barrier
from .archive import items
from .design import ROOT, LAGS, M, START, check, verify, inputs, save, dump


def reconstruct(cache,tape):
    verify("TAPE")
    ts = pd.read_csv(ROOT/"locked/calls.csv",usecols=["t"]).t.to_numpy()
    meta = []
    x = np.empty((len(ts),WIDTH,14),dtype=np.int64)
    for j,job in enumerate(items()):
        v,r = read(cache,job)
        grid = seconds(job[3]) + utc(job[0])//1000
        nominal = ts[2*j:2*j+2,None]//1000+np.arange(WIDTH)
        check(np.array_equal(grid,nominal.ravel()),job[0])
        meta.append(r)
        x[2*j:2*j+2] = v.reshape(2,WIDTH,14)
    log = pd.read_csv(tape)
    pd.testing.assert_frame_equal(pd.DataFrame(meta)[log.columns],log,check_exact=True)
    check(len(log)*2==len(ts)==1564,"date count")
    return ts,x,log


def marks(t,x,prev,new_close,lag):
    q = price(t,x,prev,lag)
    # No secondary wait: :50 is already on the five-minute polling boundary.
    q = q.drop(columns=["wait_s","wait_entry","wait_entry_ms","wait_gap"])
    q["refresh_pre_sec"] = -1
    if lag==390:
        q["refresh_pre_sec"] = barrier(x[:,300:390],new_close)[0]
    return q


def run(cache,tape,source,dest):
    p,_ = inputs(source)
    t,x,days = reconstruct(cache,tape)
    quality,daily,issues = reconcile(t,x,p,days)
    new_close = p[(t-START)//M+4,3]
    quality["refresh_close"] = new_close
    q = pd.concat([marks(t,x,quality.prior_close.to_numpy(),new_close,k) for k in LAGS])
    q = q.sort_values(["t","lag"],ignore_index=True)
    missing = (q.entry==0)|(q.end==0)
    quality["missing"] = quality.t.isin(q.loc[missing,"t"]).astype(int)
    quality["flag"] = quality[["mismatches","day_difference","missing"]].ne(0).any(axis=1).astype(int)
    for label,offset in [("entry",0),("end",1800)]:
        for tag in ["","_buy","_sell"]:
            key = label+tag
            lag_ms = q[key+"_ms"]-q.t-1000*(q.lag+offset)
            check((((q[key]==0)&(q[key+"_ms"]==0))|
                  ((q[key]>0)&lag_ms.between(0,9999))).all(),key)
    facts = dict(days=len(days),records=int(days.records.sum()),selected=int(days.selected.sum()),
                 bytes=int(days.bytes.sum()),seconds=int(days.seconds.sum()),minutes=len(t)*37,
                 day_count_differences=int(daily.difference.ne(0).sum()),
                 local_mismatches=len(issues),trigger_mismatches=int(quality.trigger_mismatch.sum()),
                 flagged=int(quality.flag.sum()),paths=len(t),quotes=len(q),
                 no_pair=int(missing.sum()),number_gap_paths=int((quality.gaps>0).sum()),
                 first_id_jumps=int(days.jumps.sum()),backwards=int(days.backwards.sum()))
    dest.mkdir(exist_ok=False,parents=True)
    for key,frame in [("quotes.csv.gz",q),("quality.csv",quality),("daily.csv",daily),
                      ("differences.csv",issues)]:
        save(frame,dest/key)
    dump(facts,dest/"facts.json")
    print(facts)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
