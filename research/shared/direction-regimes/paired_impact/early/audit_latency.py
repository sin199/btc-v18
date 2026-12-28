"""Re-read UTC seconds and reconcile every individual call, side and receipt scenario."""
from collections import defaultdict, Counter
import gzip
from pathlib import Path
from hashlib import sha256
import json
import sys
import numpy as np

from onset_clock.audit_market import seen, breach
from ..independent import (OLD, demand, read, verify_files, same, buckets, output,
                           Funding, AVERAGES)
from ..selector.audit_sweep import one
from .audit_market import HERE, SEL, EPOCH, MINUTE, old_roster, retrieve

TESTS = ["right","first","lead","early","positive","stress_positive","right_after_opposite"]


def keys():
    verify_files(HERE,"LOCK")
    a,b = old_roster()
    current = {int(r["t"]) for r in read(HERE/"locked/roster.csv.gz")}
    added = current-a-b
    return {"old":(a,sorted(a&current)), "selector":(b,sorted(b&current-a)),
            "additional":(added,sorted(added))}


def marks(folder,ids):
    with gzip.open(folder/"marks.npy.gz","rb") as f:
        data = np.load(f,allow_pickle=False)
    demand(data.shape==(len(ids),181,7),"count")
    return dict(zip(ids,data,strict=True))


def raw(kind,cache,tape,minutes,proofs,folder,check):
    group,ids = keys()[kind]
    verify_files(SEL,"QUOTES")
    daily = {r["date"]:r for r in read(SEL/"integrity/calendar/daily.csv")}
    paths = retrieve(cache,kind,group,ids,tape,daily,proofs)
    q = marks(folder,ids)
    file = minutes/"perp.npy"
    demand(sha256(file.read_bytes()).hexdigest()==json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"],
           "source minutes")
    book = np.load(file,mmap_mode="r",allow_pickle=False)
    missing = count = 0
    for t,receipts in q.items():
        prior = int(book[(t-EPOCH)//MINUTE-1,3])
        path = np.vstack([paths[t+k*MINUTE] for k in range(37)])
        start = breach(path[:360],prior)[0]
        for sec,ref in enumerate(receipts,180):
            x,a,_ = seen(path,sec,0)
            y,b,_ = seen(path,sec+1800,0)
            pre = -1 if start>=sec else start
            hit,side = breach(path[sec:sec+1800],x)
            demand(tuple(ref)==(x,a,y,b,pre,hit,side),(t,sec))
            missing += int(not x or not y)
            count += 1
    output(dict(kind=kind,anchors=len(ids),receipt_scenarios=count,price_checks=count*2,
                barrier_pairs=count,missing_pairs=missing,errors=0),check)


def audit(folder,report,dest):
    data = {}
    for name,(_,times) in keys().items():
        block = marks(folder/name,times)
        demand(data.keys().isdisjoint(block),"duplicate time")
        data.update(block)
    alerts = {(r["method"],int(r["t"])):r for r in read(report/"individual.csv.gz")}
    curves = defaultdict(Counter)
    stats = defaultdict(Counter)
    fee = Funding()
    calls = count = 0
    for r in read(HERE/"locked/roster.csv.gz"):
        t,w = int(r["t"]),r["window"]
        grid = data.pop(t)
        for method in "SOF":
            if r["take_"+method]!="True":
                continue
            record = alerts.pop((method,t))
            calls += 1
            sign = int(r[method])
            demand(sign!=0 and int(record["d"])==sign and record["window"]==w,"direction")
            v = Counter()
            for sec,result in one(grid,sign,fee):
                pre,age,side = map(int,grid[sec-180,4:])
                result["lead"] = int(pre<0 and 300<=age<1800 and side==sign)
                result["right_after_opposite"] = int(side==-sign and result["right"])
                for tag in buckets(sign):
                    curves[w,method,tag,sec].update(result)
                for metric in TESTS:
                    v[metric] += result[metric]
                    if sec in [180,360]:
                        v[metric+"_ends"] += result[metric]
                count += 1
            for k in TESTS:
                both = v[k+"_ends"]==2
                same((t,k),record[k+"_both"],both)
                same((t,k),record[k+"_n"],v[k])
                for tag in buckets(sign):
                    stats[w,method,tag,k].update(n=1,stable=int(v[k]==181),never=int(v[k]==0),
                                           endpoints=int(both),unstable=int(both and v[k]<181))
    n = len(stats)
    for row in read(report/"stable.csv"):
        w,m,g,k = row["window"],row["method"],row["group"],row["metric"]
        case = stats.pop((w,m,g,k))
        s = [curves[w,m,g,sec][k] for sec in range(180,361)]
        case.update(minimum=min(s),maximum=max(s))
        for col,num in case.items():
            same((m,g,k,col),row[col],num)
    lines = len(curves)
    for row in read(report/"curve.csv.gz"):
        w,m,g,delay = row["window"],row["method"],row["group"],int(row["lag"])
        case = curves.pop((w,m,g,delay))
        demand(int(row["wait"])==delay-60,"clock")
        for col in row.keys()-{"window","method","group","lag","wait"}:
            val = case[col]
            if col in AVERAGES:
                val = val/case["priced"] if case["priced"] else None
            same((w,m,g,delay,col),row[col],val)
    demand(not alerts and not data and not curves and not stats and count==calls*181, "incomplete audit")
    output(dict(calls=calls,scenarios=count,unique_time_scenarios=2256*181,
           curves=lines,stability_rows=n,errors=0),dest)


if __name__=="__main__":
    if sys.argv[1]=="raw":
        raw(sys.argv[2],*map(Path,sys.argv[3:]))
    elif sys.argv[1]=="audit":
        audit(*map(Path,sys.argv[2:]))
    else:
        raise ValueError("use raw or audit")
