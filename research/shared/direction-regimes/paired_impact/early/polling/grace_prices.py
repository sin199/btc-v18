"""Price only the one new receipt second per distinct historical time."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from ...base import check,save
from ...independent import verify_files,read,output,OLD,demand
from ...delivery import C,windows
from ..latency import old_items,selector_items,items,route
from ..audit_latency import keys
from ..audit_market import retrieve
from ..learn import SEL,ROOT
from onset_clock.audit_market import seen,breach
from .marks import direction,first
from .inbox import HERE


def build(old,price,extra,dest):
    verify_files(HERE,"RESTART")
    ref = pd.read_csv(HERE/"bars.csv.gz").query("elapsed==1").set_index("t")
    calls = pd.read_csv(HERE/"restart/receipts.csv").drop_duplicates(["t","received"]).set_index("t")
    check(calls.index.is_unique,"one receipt")
    tracks = route()
    tables = []
    for key,cache,supplier in [("old",old,old_items),("selector",price,selector_items),
                               ("additional",extra,items)]:
        times = tracks.loc[tracks.source==key,"t"].to_numpy()
        buf = windows(cache,times,supplier())
        lags = (calls.loc[times,"received"].to_numpy()-times)//1000
        check(np.isin(lags,list(range(91,332,60))).all(),"phase")
        for offset in range(91,332,60):
            ids = lags==offset
            x = buf[ids]
            t = times[ids]
            ms,a = first(x,offset).T
            mt,b = first(x,offset+1800).T
            pre,_ = direction(x[:,:offset],ref.loc[t,"previous"].to_numpy())
            hit,d = direction(x[:,offset:offset+1800],a)
            tables.append(pd.DataFrame(dict(t=t,lag=offset,entry=a,entry_ms=ms,end=b,end_ms=mt,
                                            pre_sec=pre,hit_sec=hit,first_side=d)))
        del buf
    data = pd.concat(tables,ignore_index=True).sort_values("t",ignore_index=True)
    check(data.t.equals(tracks.t),"full schedule")
    save(data,dest)


def audit(old,price,extra,proofs,quotes,dest):
    verify_files(HERE,"RESTART")
    verify_files(HERE,"LOCK")
    prior = {int(r["t"]):int(r["previous"]) for r in read(HERE/"bars.csv.gz")}
    book = {int(r["t"]):{k:int(v) for k,v in r.items()} for r in read(quotes)}
    info = {r["date"]:r for r in read(SEL/"integrity/calendar/daily.csv")}
    table = keys()
    cases = missing = 0
    for tag,cache,source in (("old",old,OLD/"tape.csv"),("selector",price,SEL/"tape.csv"),
                             ("additional",extra,ROOT/"trades.csv")):
        all_t,ids = table[tag]
        blocks = retrieve(cache,tag,all_t,ids,source,info,proofs)
        for t in ids:
            lag = 31+60*next(i for i in range(1,6) if (t//60000+i)%5==0)
            path = np.vstack([blocks[t+j*60000] for j in range(37)])
            a,x,_ = seen(path,lag,0)
            b,y,_ = seen(path,lag+1800,0)
            hit,d = breach(path[lag:lag+1800],a)
            pre = breach(path[:lag],prior.pop(t))[0]
            v = book.pop(t)
            demand(v["lag"]==lag and [v[k] for k in C]==[a,x,b,y,pre,hit,d],"price or order")
            missing += int(a*b==0)
            cases += 1
        del blocks
    demand(not prior and not book and cases==sum(1 for _ in read(quotes)),"all prices")
    output(dict(errors=0,receipts=cases,prices=cases*2,missing=missing),dest)


if __name__=="__main__":
    {"build":build,"audit":audit}[sys.argv[1]](*map(Path,sys.argv[2:]))
