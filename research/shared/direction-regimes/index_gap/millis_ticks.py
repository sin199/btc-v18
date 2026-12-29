"""Resolve subsecond uncertainty by changes in the set of feasible first trades."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,OLD,DAY,M,check,verify,previous,save
from .trades import parse

N=180001
FIELDS=["entry_ms","entry","end_ms","end"]


def changes(stamps,start):
    # For receipt r the trade at u can be first only for u-9999 <= r <= u.
    y=stamps-start
    z=np.concatenate([y-9999,y+1])
    return z[(z>0)&(z<N)]


def first(ms,prices,seek):
    idx=ms.searchsorted(seek,side="left")
    chosen=idx.clip(max=len(ms)-1)
    good=(idx<len(ms))&(ms[chosen]<seek+10000)
    return np.where(good,ms[chosen],0),np.where(good,prices[chosen],0)


def resolve(t,prints):
    data=np.array([(u,p) for u,p,_,_ in prints],dtype="<i8")
    ms,px=data.T
    check((np.diff(ms)>=0).all() and (px>0).all(),"ordered prices")
    start=t+3*M
    edges=np.unique(np.concatenate(([0,N],changes(ms,start),changes(ms,start+30*M))))
    a,b=first(ms,px,start+edges[:-1])
    c,d=first(ms,px,start+30*M+edges[:-1])
    width=np.diff(edges)
    good=(a!=0)&(c!=0)
    diff=d-b
    check(good.any() and width.sum()==N,"coverage")
    table=np.repeat(np.column_stack([a,b,c,d]).astype("<i8"),width,axis=0)
    report=dict(t=t,valid_ms=int(width[good].sum()),higher_ms=int(width[good&(diff>0)].sum()),
                lower_ms=int(width[good&(diff<0)].sum()),flat_ms=int(width[good&(diff==0)].sum()),
                low=int(diff[good].min()),high=int(diff[good].max()),trades=len(ms),
                path_sha=sha256(table.tobytes()).hexdigest())
    return report,table[::1000]


def run(cache,dest):
    verify("SUBSECOND_COVER","RECEIPT_MARKET","RECEIPT_DAYS")
    previous("days.csv","tape.csv","market/quality.csv.gz")
    cover=pd.read_csv(HERE/"millis-cover/envelopes.csv").set_index("t")
    need=cover.index[cover.need_ticks.eq(1)].tolist()
    check(need and not dest.exists(),"residual and destination")
    calendar=pd.read_csv(OLD/"days.csv").set_index("date").to_dict("index")
    counts=pd.read_csv(OLD/"tape.csv").set_index("date").to_dict("index")
    quality=pd.read_csv(OLD/"market/quality.csv.gz").set_index("t")
    grid=pd.read_csv(HERE/"seconds-market/paths.csv.gz",usecols=["t","lag",*FIELDS]).set_index("t")
    used=defaultdict(list)
    for t in need:
        for day in range(t//DAY,(t+37*M-1)//DAY+1):
            used[day*DAY].append(t)
    cache.mkdir(exist_ok=True,parents=True)
    jobs=[]
    for day,bucket in sorted(used.items()):
        label=pd.Timestamp(day,unit="ms").date().isoformat()
        jobs.append((label,day,calendar[label],counts[label],bucket,cache))
    parts=defaultdict(list)
    evidence=[]
    with ProcessPoolExecutor(3) as pool:
        for trades,info in pool.map(parse,jobs):
            evidence.append(info)
            for t,ticks in trades.items():
                parts[t].extend(ticks)
            print(info["date"],info["records"],info["used"],flush=True)
    answers=[]
    for t in need:
        check(len(parts[t])==quality.loc[t,"observed"],"total trades")
        answer,aligned=resolve(t,parts[t])
        check(np.array_equal(grid.loc[t].sort_values("lag")[FIELDS].to_numpy(),aligned),"integer anchors")
        b=cover.loc[t]
        check(b.cover_min<=answer["low"]<=b.grid_min and b.grid_max<=answer["high"]<=b.cover_max,
              "path extremum escaped enclosure")
        answers.append(answer)
    dest.mkdir()
    save(pd.DataFrame(evidence),dest/"days.csv")
    save(pd.DataFrame(answers),dest/"counts.csv")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
