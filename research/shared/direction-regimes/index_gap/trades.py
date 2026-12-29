"""Re-open public trade archives for predeclared checks. Do not use the second tables."""
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
import io
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd

from ny_close.spotcheck import load,lookup,touch
from .base import verify,previous,check,OLD,HERE,DAY,M,LAGS,MAIN,save,dump


def sample(minutes):
    verify("LOCK","PREDICT_CHECK")
    previous("days.csv","tape.csv","market/quality.csv.gz","market/quotes.csv.gz","settlements.csv")
    calls=pd.read_csv(HERE/"locked/calls.csv")
    quotes=pd.read_csv(OLD/"market/quotes.csv.gz")
    quality=pd.read_csv(OLD/"market/quality.csv.gz").set_index("t")
    rates=pd.read_csv(OLD/"settlements.csv").event_ms.to_numpy()
    selected=defaultdict(set)
    for k,g in calls.groupby("block"):
        for label,part in [("pool",g),("X",g[g.X_sent!=0])]:
            if len(part):
                selected[int(part.t.iloc[0])].add(label+"_first")
                selected[int(part.t.iloc[-1])].add(label+"_last")
    for i in quality.loc[calls.t].query("mismatches>0").index:
        selected[int(i)].add("minute_difference")
    # Additional post-registration spot check of minute-ambiguous cases.
    for stamp in pd.read_csv(minutes/"differences.csv").t.unique():
        selected[int(stamp)].add("additional_minute_check")
    diff=calls[(calls.X_sent!=0)&(calls.X_sent!=calls.B_raw)]
    if len(diff):
        selected[int(diff.t.iloc[0])].add("first_different")
    for tag,subset in [("pool",calls.t),("X",calls.t[calls.X_sent!=0])]:
        q=quotes[quotes.t.isin(subset)&quotes.lag.isin(MAIN)]
        crossed=rates.searchsorted(q.end_ms,side="right")>rates.searchsorted(q.entry_ms,side="right")
        if crossed.any():
            selected[int(q.loc[crossed,"t"].min())].add(tag+"_first_fee")
    return dict(sorted(selected.items())),quotes.set_index(["t","lag"]),quality


def parse(task):
    date,start,row,counts,windows,cache=task
    path=cache/(date+".zip")
    buf=load(date,row,path if path.exists() else None)
    if not path.exists():
        with path.open("xb") as f:
            f.write(buf)
    data={t:[] for t in windows}
    n=oid=last=gaps=0
    with ZipFile(io.BytesIO(buf)) as z:
        with z.open("BTCUSDT-trades-"+date+".csv") as f:
            for line in f:
                if not n and line.startswith(b"id,"):
                    continue
                key,price,_,_,ms,side=line.split(b",")
                stamp,trade_id=int(ms),int(key)
                check(trade_id>oid and stamp>=last and start<=stamp<start+DAY,"time or id")
                jump=bool(n and trade_id!=oid+1)
                gaps+=jump
                n+=1
                oid,last=trade_id,stamp
                if stamp<windows[0] or stamp>=windows[-1]+37*M:
                    continue
                t=windows[bisect_right(windows,stamp)-1]
                if stamp>=t+37*M:
                    continue
                px=Decimal(price.decode())*100
                flag=side.strip().lower()
                check(px==int(px) and px>0 and flag in (b"true",b"false",b"1",b"0"),"quote type")
                data[t].append((stamp,int(px),flag in (b"true",b"1"),jump))
    check(n==counts["records"] and gaps==counts["jumps"] and len(buf)==counts["bytes"],date)
    return data,dict(date=date,sha256=row["sha256"],bytes=len(buf),records=n,id_gaps=gaps,
                     used=sum(map(len,data.values())))


def run(cache,minutes,dest):
    times,q,quality=sample(minutes)
    calendar=pd.read_csv(OLD/"days.csv").set_index("date").to_dict("index")
    counts=pd.read_csv(OLD/"tape.csv").set_index("date").to_dict("index")
    days=defaultdict(list)
    for t in times:
        for d in range(t//DAY,(t+37*M-1)//DAY+1):
            days[d*DAY].append(t)
    cache.mkdir(parents=True,exist_ok=True)
    jobs=[]
    for d,windows in sorted(days.items()):
        date=pd.Timestamp(d,unit="ms").date().isoformat()
        jobs.append((date,d,calendar[date],counts[date],windows,cache))
    evidence=[]
    daily=[]
    pending=defaultdict(list)
    with ProcessPoolExecutor(3) as pool:
        for data,info in pool.map(parse,jobs):
            daily.append(info)
            for t,v in data.items():
                pending[t].extend(v)
                if t+37*M>pd.Timestamp(info["date"]).value//10**6+DAY:
                    continue
                prints=pending.pop(t)
                check(len(prints)==quality.loc[t,"observed"],"window count")
                for lag in LAGS:
                    start=t+lag*1000
                    end=start+30*M
                    expected=q.loc[(t,lag),:]
                    actual={}
                    for name,stamp in [("entry",start),("end",end)]:
                        for ext,side in [("",None),("_buy",False),("_sell",True)]:
                            key=name+ext
                            actual[key],actual[key+"_ms"],actual[key+"_gap"]=lookup(prints,stamp,side)
                    actual["hit_sec"],actual["first_side"]=touch(prints,start,end,actual["entry"])
                    actual["pre_sec"]=touch(prints,t,start,int(quality.loc[t,"prior_close"]))[0]
                    actual["gap_path"]=int(any(item[3] and item[0]<end for item in prints))
                    wrong={k:(v,expected[k]) for k,v in actual.items() if v!=expected[k]}
                    check(not wrong,(t,lag,wrong))
                    details={}
                    if "additional_minute_check" in times[t] and lag in MAIN:
                        px=actual["entry"]
                        for side,sign in (("up",1),("down",-1)):
                            details[side+"_first_ms"]=next((ms for ms,v,_,_ in prints
                                if start<=ms<end and sign*(v-px)*500>=px),0)
                    evidence.append(dict(t=t,reason="|".join(sorted(times[t])),lag=lag,**actual,**details))
            print(info["date"],info["records"],flush=True)
    check(not pending and len(evidence)==len(times)*len(LAGS),"sample incomplete")
    result=dict(days=len(daily),bytes=sum(r["bytes"] for r in daily),
                public_rows=sum(r["records"] for r in daily),used=sum(r["used"] for r in daily),
                times=len(times),lags=len(LAGS),paths=len(evidence),price_triplets=len(evidence)*6,
                errors=0)
    dest.mkdir()
    report=pd.DataFrame(evidence)
    for key in ("up_first_ms","down_first_ms"):
        if key in report:
            report[key]=report[key].astype("Int64")
    save(report,dest/"checks.csv")
    save(pd.DataFrame(daily),dest/"days.csv")
    dump(result,dest/"facts.json")
    print(result)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
