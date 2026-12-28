"""Opposite-direction pairing: start with delivery stamps and find waves and changes."""
from bisect import bisect_left
from collections import defaultdict,Counter
from pathlib import Path
import sys

from ...independent import read,demand,same,output,Funding,buckets,month,AVERAGES,verify_files
from .audit import price,counters,validate
from .inbox import HERE


def sums(path,items,columns):
    n = len(items)
    for r in read(path):
        names = tuple(r[k] for k in columns)
        total = items.pop(names)
        for k in AVERAGES:
            total[k] = total[k]/total["priced"] if total["priced"] else None
        total["accuracy"] = total["right"]/total["n"]
        for k in r.keys()-set(columns):
            same((names,k),r[k],total[k])
    demand(not items,path)
    return n


def run(folder,dest):
    verify_files(HERE,"RESTART")
    verify_files(HERE,"EXTRA")
    verify_files(HERE,"RESULTS")
    rates = {int(r["t"]):{k:int(v) for k,v in r.items()} for r in read(HERE/"grace.csv.gz")}
    baseline = {(r["method"],int(r["t"]),r["scenario"]):r for r in read(HERE/"counts/ledger.csv.gz")
                if r["phase"]=="0"}
    done = {(int(r["t"]),r["method"]):r for r in read(folder/"ledger.csv.gz")}
    count = len(done)
    demand(count==sum(1 for _ in read(folder/"ledger.csv.gz")),"no duplicates")
    events,den = counters()
    fund = Funding()
    periods,units,waves,changes = [defaultdict(Counter) for _ in range(4)]
    mark = set()
    for q in read(HERE/"restart/receipts.csv"):
        t,m,d = int(q["t"]),q["method"],int(q["d"])
        target = int(q["received"])
        w = "primary" if t<1780272000000 else "recent"
        r = done.pop((t,m))
        obs = rates[t]
        demand(r["window"]==w and int(r["d"])==d and target==int(r["received"])==t+obs["lag"]*1000,
               "constant time shift")
        demand(r["month"]==month(t) and r["batch"]=="True" and r["phase"]=="0" and
               r["scenario"]=="grace" and r["n"]=="1","calendar")
        vals = price(obs,d,fund)
        for k,v in {**vals,**obs}.items():
            same((t,k),r[k],v)
        flags = {k:v for k,v in vals.items() if v is not None}
        flags["n"] = 1
        periods[w,m,month(t)].update(flags)
        for group in buckets(d):
            units[w,m,group].update(flags)
        for mode in ("ready","late"):
            other = baseline.pop((m,t,mode))
            diff = (target-int(other["received"]))//1000
            demand(diff==(-299 if mode=="late" and (t+60000)%300000==0 else 1),"boundary change")
            z = changes[w,m,str(diff),mode]
            z["n"] += 1
            for k in ("right","first","lead","early"):
                old = other[k]=="True"
                z[k+"_gain"] += int(not old and vals[k])
                z[k+"_loss"] += int(old and not vals[k])
                z[k+"_both"] += int(old and vals[k])
        for edge in ("0","59"):
            for g in ["up","down","all"]:
                waves[w,m,edge,g]["total"] = den[w,g]
            low = target-int(edge)*1000+300000
            j = bisect_left(events[w],(low,-2))
            if j<len(events[w]) and events[w][j][0]<=low+1500000:
                touch,side = events[w][j]
                demand((m,edge,touch) not in mark,"wave overlap")
                mark.add((m,edge,touch))
                for g in ("all","up" if side==1 else "down"):
                    waves[w,m,edge,g]["aligned" if d==side else "opposite"] += 1
    demand(not done and not baseline,"incomplete comparison")
    names = ["window","method"]
    output(dict(ledger=count,monthly=sums(folder/"months.csv",periods,names+["month"]),
        groups=sums(folder/"summary.csv",units,names+["group"]),
        wave_counts=validate(folder/"waves.csv",waves,names+["edge","group"]),
        differences=validate(folder/"changes.csv",changes,names+["delta","reference"]),
        errors=0),dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
