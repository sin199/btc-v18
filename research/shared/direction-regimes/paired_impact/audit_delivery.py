"""Audit 181 receipt seconds: daily UTC minute keys, integer barriers and Decimal cash."""
from collections import Counter,defaultdict
import gzip
from pathlib import Path
import sys
import numpy as np
from onset_clock.audit_market import seen,breach
from .audit_probes import chunks,decode
from .independent import (HOME,OLD,verify_files,demand,Funding,buckets,
                          AVERAGES,read,output,same)

B = HOME/"stagger"
FIELDS = ("first","right","early","positive","stress_positive")


def load(folder):
    verify_files(HOME,"STAGGER")
    verify_files(HOME,"LOCK")
    alerts = list(read(B/"locked/selected.csv"))
    with gzip.open(folder/"marks.npy.gz","rb") as source:
        prices = np.load(source,allow_pickle=False)
    demand(prices.shape==(len(alerts),181,7),"mark dimensions")
    return alerts,prices


def reprice(old,fresh,market,data,dest):
    alerts,q = load(data)
    book = np.load(market/"perp.npy",mmap_mode="r",allow_pickle=False)
    cases = 0
    for k,cache,manifest in [(True,old,OLD/"tape.csv"),(False,fresh,B/"tape.csv")]:
        keys = {int(r["t"]):j for j,r in enumerate(alerts) if (r["clock"]=="K")==k}
        if k:
            times = {int(r["t"]) for r in read(OLD/"locked/selected.csv")}
            times.update(int(r["t"]) for r in read(OLD/"locked/states.csv.gz") if r["reason"]=="cooldown")
        else:
            times = set(keys)
        schedule = chunks(times)
        retain = {t//1000+offset for t in keys for offset in range(0,2220,60)}
        tape = {}
        for rec in read(manifest):
            day = rec["date"]
            stamps = schedule[day]
            if not retain.intersection(stamps):
                continue
            a = decode(day,stamps,cache,rec)
            for s,y in zip(stamps,a,strict=True):
                if s in retain:
                    tape[s] = y
        demand(tape.keys()==retain,"no tape")
        for start,j in keys.items():
            z = np.vstack([tape[start//1000+r] for r in range(0,2220,60)])
            prior = book[(start-1638316800000)//60000-1,3]
            lead = breach(z[:360],prior)[0]
            for delay in range(180,361):
                x,ms,_ = seen(z,delay,0)
                y,stop,_ = seen(z,delay+1800,0)
                before = -1 if lead>=delay else lead
                expected = (x,ms,y,stop,before,*breach(z[delay:delay+1800],x))
                demand(tuple(q[j,delay-180])==expected,("receipt",start,delay))
                cases += 1
    output(dict(distinct_anchors=len(alerts),receipt_times=cases,prints=cases*2,
                motion_checks=cases,mismatches=0),dest)


def check_curve(refs,curves,report):
    alerts,marks = load(refs)
    new = {int(r["t"]):int(r["X"]) for r in read(HOME/"locked/votes.csv.gz") if r["clock"]=="K"}
    costs = Funding()
    summary,stability = defaultdict(Counter),defaultdict(Counter)
    individual = {(int(r["t"]),r["method"]):r for r in read(curves/"individual.csv.gz")}
    n_scenarios = n_calls = 0
    for j,a in enumerate(alerts):
        t,w,c = int(a["t"]),a["window"],a["clock"]
        for name,d in [(c,int(a["direction"]))]+([("X",new[t])] if c=="K" else []):
            counts = Counter()
            record = individual.pop((t,name))
            demand(record["window"]==w and int(record["d"])==d,"direction or window")
            for delay,(x,m,y,stop,pre,h,side) in enumerate(marks[j].tolist(),180):
                v = costs.result(m,x,stop,y,d).copy()
                clean = h>=300 and h<1800 and pre==-1 and side==d
                v.update(first=int(side==d and x!=0),first_wrong=int(side==-d and x!=0),
                         early=int(clean and v["right"]),pre_move=int(pre!=-1),
                         first_fast=int(h in range(300)),no_touch=int(h==-1 and x!=0),
                         no_entry=int(x==0),tie=int(side==0 and h!=-1))
                ready = {field:value for field,value in v.items() if value is not None}
                for tag in buckets(d):
                    summary[w,name,tag,delay].update(ready)
                for f in FIELDS:
                    counts[f] += v[f]
                    if delay in (180,360):
                        counts[f+"_edge"] += v[f]
                n_scenarios += 1
            for f in FIELDS:
                both = counts[f+"_edge"]==2
                same((t,f),record[f+"_n"],counts[f])
                same((t,f),record[f+"_ends"],both)
                for tag in buckets(d):
                    spans = stability[w,name,tag]
                    spans[f+"_ends"] += both
                    spans[f+"_all"] += counts[f]==181
                    spans[f+"_none"] += counts[f]==0
                    spans[f+"_unstable"] += both and counts[f]!=181
            for tag in buckets(d):
                stability[w,name,tag]["n"] += 1
            n_calls += 1
    lines = len(summary)
    for row in read(curves/"curve.csv.gz"):
        s = row["window"],row["method"],row["group"],int(row["lag"])
        demand(int(row["wait"])==s[-1]-(90 if s[1]=="X" else 60),s)
        item = summary.pop(s)
        for k in row.keys()-{"window","method","group","lag","wait"}:
            expected = item[k]
            if k in AVERAGES:
                expected = expected/item["priced"] if item["priced"] else None
            same((s,k),row[k],expected)
    for r in read(curves/"stable.csv"):
        key = r["window"],r["method"],r["group"]
        item = stability.pop(key)
        for k in r.keys()-{"window","method","group"}:
            same((key,k),r[k],item[k])
    demand(not individual and not summary and not stability,"missing records")
    output(dict(direction_records=n_calls,scenarios=n_scenarios,curves=lines,mismatches=0),report)


if __name__=="__main__":
    {"raw":reprice,"score":check_curve}[sys.argv[1]](*map(Path,sys.argv[2:]))
