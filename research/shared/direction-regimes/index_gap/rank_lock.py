"""Match the frozen directional candidates strictly to their past, without reading market outcomes."""
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path
import csv
import gzip
import sys

import pandas as pd

from near.archive import fetch
from .base import OLD,HERE,SPANS,DAY,M,digest,previous,verify,save,check,dump

ROOT="https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"


def names():
    previous("days.csv")
    known={}
    daily=(HERE.parent/"premium/gaps/whole/days.csv",OLD/"days.csv",HERE.parent/"ny_close/days.csv")
    check(digest(daily[0])=="6173d66318311b56fd5825ed07f32c2c06be1ab8b6c8c8f582ce76f6f7b06a7c" and
          digest(daily[2])=="e7f457b5657e252c0f3b09d5f81ac6085231e8c5af67c42c3befd6b2b524dd0b","earlier sources")
    for file in daily:
        with file.open() as f:
            for r in csv.DictReader(f):
                check(known.setdefault(r["date"],r["sha256"])==r["sha256"],"archived conflict")
    for stamp in range(SPANS["primary"][0],SPANS["recent"][1],DAY):
        date=pd.Timestamp(stamp,unit="ms").date().isoformat()
        name=f"BTCUSDT-trades-{date}.zip"
        code=known.get(date)
        if code is None:
            code,member=fetch(ROOT+name+".CHECKSUM").decode().split()
            check(member.lstrip("*")==name,"checksum member")
        check(len(code)==64 and code.isalnum(),"checksum")
        yield dict(date=date,url=ROOT+name,sha256=code,previous=int(date in known))


def assign(records):
    pending=defaultdict(list)
    for current in records:
        t=current["t"]
        basket=pending[current["block"],current["side"],current["clocks"]]
        current["control"]=0
        if not current["passed"]:
            basket.append(t)
            current["status"]="rejected"
            continue
        i=bisect_right(basket,t-60*M)-1
        if i<0:
            current["status"]="no_predecessor"
        elif basket[i]<t-7*DAY:
            current["status"]="too_old"
        else:
            current["status"]="matched"
            current["control"]=basket.pop(i)


def design():
    previous("locked/states.csv.gz")
    with gzip.open(OLD/"locked/states.csv.gz","rt") as f:
        by_t={}
        for r in csv.DictReader(f):
            t=int(r["t"])
            rec=by_t.setdefault(t,dict(t=t,window=r["window"],block=int(r["block"]),
                side=int(r["direction"]),clocks="",passed=0,local=0,merged=0,Z=0))
            check(r["clock"] not in rec["clocks"] and int(r["direction"])==rec["side"]
                  and rec["side"] in (1,-1) and int(r["block"])==rec["block"],"dedup")
            rec["clocks"]+=r["clock"]
            rec["passed"]|=int(r["reason"] in ("cooldown","send"))
            rec["local"]|=int(r["reason"]=="send")
    with (HERE/"timing-lock.csv").open() as f:
        for r in csv.DictReader(f):
            item=by_t[int(r["t"])]
            check(item["local"]==1 and int(r["old"])==item["side"],"original signs")
            item["merged"]=1
            item["Z"]=int(r["Z_sent"]!="0")
    dataset=[]
    for t in sorted(by_t):
        row=by_t[t]
        row["clocks"]="".join(sorted(row["clocks"]))
        dataset.append(row)
    assign(dataset)
    return pd.DataFrame(dataset)


def run(dest):
    verify("PAIR_DESIGN","TIMING_LOCK")
    check(not dest.exists(),"fresh directory")
    df=design()
    sources=pd.DataFrame(names())
    check(len(sources)==1096 and len(df)==183019,"calendar")
    size=df.groupby(["window","side","status"]).size().reset_index(name="n")
    dest.mkdir()
    save(df,dest/"decisions.csv.gz")
    save(sources,dest/"days.csv")
    save(size,dest/"counts.csv")
    cfg=dict(rows=len(df),passed=int(df.passed.sum()),matched=int(df.control.gt(0).sum()),
             prior_days=int(sources.previous.sum()),days=len(sources))
    dump(cfg,dest/"facts.json")
    print(cfg)


if __name__=="__main__":
    run(Path(sys.argv[1]))
