"""Independent row-wise validation using decimal settlements, calendar lookup and order statistics."""
from collections import Counter,defaultdict
import json
from pathlib import Path
from statistics import median
import sys

import numpy as np

from ..audit_stats import bounds
from ..independent import (Funding, HOME, AVERAGES, month, same, read, demand, buckets, output, verify_files)

ROOT = HOME/"early"
SIMPLE = ("long","short","last","fade1","move15","fade15","flow5","counter5")
TOOLS = ("S","O","F","SO","OS",*SIMPLE)
DELAYS = (180,360)
TOUCH = ("first_correct","first_opposite","decisive","no_entry","tie","no_touch","pre_move","fast",
         "lead","early","right_after_opposite","first_then_wrong","lead_then_wrong")
BOTH = ("right","lead","early","first_correct","decisive","positive","stress_positive")
WINDOWS = {"primary":[f"{k//12}-{k%12+1:02d}" for k in range(2023*12+11,2026*12+5)],
           "recent":["2026-"+f"{j:02d}" for j in range(6,12)]}


def expected():
    verify_files(ROOT,"LOCK")
    want = {}
    for r in read(ROOT/"locked/roster.csv.gz"):
        for m in TOOLS:
            clock = "S" if m in SIMPLE else m[0]
            field = m if m in SIMPLE else m[-1]
            if r["take_"+clock]=="True":
                want[m,int(r["t"])] = (r["window"],int(r[field]))
    return want


def quote(raw, side, first, fund):
    def pair(name,sign):
        if not first and side==0:
            return 0,0
        c = name+("" if first else "_buy" if sign==1 else "_sell")
        return raw[c],raw[c+"_ms"]
    x,a = pair("entry",side)
    y,b = pair("end",-side)
    v = fund.result(a,x,b,y,side).copy()
    if first:
        hit = raw["first_side"]
        h = raw["hit_sec"]
        correct = int(hit!=0 and hit==side)
        opposite = int(hit!=0 and hit==-side)
        before = int(raw["pre_sec"]>=0)
        lead = int(before==0 and h in range(300,1800) and correct)
        against = int(side!=0 and v["truth"]==-side)
        v.update(hit_sec=h,first_side=hit,first_correct=correct,first_opposite=opposite,
            decisive=int(x!=0 and hit!=0),lead=lead,early=lead*v["right"],no_entry=int(x==0),
            fast=int(h in range(300)),pre_move=before,tie=int(h!=-1 and hit==0),
            no_touch=int(h<0 and x>0),right_after_opposite=opposite*v["right"],
            first_then_wrong=correct*against,lead_then_wrong=lead*against)
    v.update(gap_path=raw["gap_path"],entry=x,end=y,entry_ms=a,end_ms=b,issued=1)
    return v


def row_checks(market,results):
    fund = Funding()
    signs = expected()
    prices = {(int(r["t"]),int(r["lag"])):{k:int(v) for k,v in r.items()}
              for r in read(market/"quotes.csv.gz")}
    flags = {int(r["t"]):int(r["flag"]) for r in read(market/"quality.csv.gz")}
    summary = defaultdict(Counter)
    keep = {}
    for name,mode in (("ledger","first"),("aggressive","aggressive")):
        seen = set()
        for row in read(results/(name+".csv.gz")):
            m,t,k = row["method"],int(row["t"]),int(row["lag"])
            w,d = signs[m,t]
            demand(row["mode"]==mode and row["clock"]=="K" and k in (180,210,270,360,390)
                   and row["window"]==w and int(row["d"])==d and (m,t,k) not in seen, (m,t,k))
            seen.add((m,t,k))
            first = mode=="first"
            v = quote(prices[t,k],d,first,fund)
            v["flag"] = flags[t]
            for field in row.keys()-{"method","t","lag","mode","window","clock","d"}:
                same((m,t,k,field),row[field],v[field])
            if first and k in DELAYS:
                keep[m,t,k] = v
            parts = {a:b for a,b in v.items() if b is not None}
            for tag in buckets(d):
                summary[w,m,mode,k,tag].update(parts)
        demand(len(seen)==5*len(signs),name)
    return signs,summary,keep


def check_groups(results,summary):
    found = set()
    for row in read(results/"summary.csv"):
        key = row["window"],row["method"],row["mode"],int(row["lag"]),row["group"]
        demand(key in summary and key not in found,"group key")
        found.add(key)
        v = summary[key]
        rates = dict(accuracy=v["right"]/v["n"],first_per_signal=v["first_correct"]/v["n"],
             first_given_touch=v["first_correct"]/v["decisive"] if v["decisive"] else None,
             lead_per_signal=v["lead"]/v["n"])
        for k in row.keys()-{"window","method","mode","lag","group"}:
            x = v[k]
            if k in AVERAGES:
                x = x/v["priced"] if v["priced"] else None
            elif key[2]!="first" and k in (*TOUCH,"first_per_signal","first_given_touch","lead_per_signal"):
                x = None
            elif k in rates:
                x = rates[k]
            same((key,k),row[k],x)
    demand(found==summary.keys(),"omitted sides")


def checks_calendar(results,signs,keep):
    cells = {(w,m,s):Counter() for w in WINDOWS for m in TOOLS for s in WINDOWS[w]}
    totals = defaultdict(Counter)
    for (m,t),(w,d) in signs.items():
        acc = cells[w,m,month(t)]
        acc.update(n=1,longs=int(d>0),shorts=int(d<0))
        for k in DELAYS:
            v = keep[m,t,k]
            acc.update({col+"_"+str(k):val for col,val in v.items() if val is not None})
            acc["long_ok_"+str(k)] += int(d==1 and v["right"])
            acc["short_ok_"+str(k)] += int(d==-1 and v["right"])
        for f in BOTH:
            acc["both_"+f] += int(all(keep[m,t,k][f] for k in DELAYS))
    seen = set()
    for r in read(results/"monthly.csv"):
        a = r["window"],r["method"],r["month"]
        demand(a not in seen,"month")
        seen.add(a)
        x = cells[a]
        for col in r.keys()-{"window","method","month"}:
            val = x[col]
            if col.startswith(("net_bp_","stress_bp_")) and not x["priced_"+col[-3:]]:
                val = None
            same((a,col),r[col],val)
        totals[a[:2]].update(x)
    demand(seen==cells.keys(),"missing month")
    found = set()
    for r in read(results/"frequency.csv"):
        w,m = r["window"],r["method"]
        groups = [cells[w,m,s] for s in WINDOWS[w]]
        n = [g["n"] for g in groups]
        ok = [g["n"]>0 and all(g[f"right_{k}"]>=g["n"]*7/10 for k in DELAYS) for g in groups]
        yes = dict(months=len(n),n=sum(n),per_month=sum(n)/len(n),minimum=min(n),maximum=max(n),
           median=median(n),empty=n.count(0),at_least_20=sum(k>=20 for k in n),both_70=sum(ok),
           both_70_and_20=sum(k>=20 and good for k,good in zip(n,ok,strict=True)))
        for col in r.keys()-{"window","method"}:
            same((w,m,col),r[col],yes.get(col,totals[w,m][col]))
        demand((w,m) not in found,"duplicate frequency")
        found.add((w,m))
    demand(found==totals.keys(),"frequency")
    return cells,totals


def switches(results,signs,keep):
    missing = {(w,k,a,b,f) for w in WINDOWS for k in DELAYS for a,b in [
               ("S","SO"),("O","OS"),("S","fade15")] for f in ("right","lead","first_correct","early")}
    for r in read(results/"switches.csv"):
        w,k,a,b,f = r["window"],int(r["lag"]),r["lhs"],r["rhs"],r["metric"]
        missing.remove((w,k,a,b,f))
        n = Counter()
        for (m,t),(scope,d) in signs.items():
            if m!=a or w!=scope:
                continue
            x,y = keep[a,t,k][f],keep[b,t,k][f]
            n.update(n=1,different=int(d!=signs[b,t][1]))
            n[("neither","lost","gained","both")[2*x+y]] += 1
        for col in ("n","different","both","lost","gained","neither"):
            same(col,r[col],n[col])
    demand(not missing,"direction switches")


def resample(results,group):
    dates = WINDOWS["primary"]
    draws = np.random.default_rng(28122624).choice(30,(20000,30),replace=True)
    def rate(m,k):
        num,n = [np.array([group["primary",m,dt][f] for dt in dates],np.int64) for f in (k,"n")]
        den = n[draws].sum(1)
        return np.r_[num.sum()/n.sum(), num[draws].sum(1)/np.where(den,den,np.nan)]
    remaining = {(k,tag) for k in ("both_lead","right_180","right_360") for tag in ("F","O","SO","best")}
    positive = 0
    for row in read(results/"intervals.csv"):
        k,tag = row["metric"],row["reference"]
        remaining.remove((k,tag))
        q = rate("S",k)
        if tag=="best":
            block = [rate(m,k) for m in SIMPLE]
            base = np.maximum.reduce(block)
            label = "+".join(m for m,values in zip(SIMPLE,block,strict=True) if values[0]==base[0])
        else:
            base,label = rate(tag,k),tag
        demand(label==row["rule"],"baseline")
        gap = q-base
        empty = int((~np.isfinite(gap[1:])).sum())
        a,b = bounds(gap[1:],.05/24) if not empty else (None,None)
        positive += int(not empty and a>0)
        for c,x in dict(rate=q[0],control=base[0],diff=gap[0],lower=a,upper=b,empty=empty).items():
            same(c,row[c],x)
    demand(not remaining,"intervals")
    return positive


def run(market,waves,results,dest):
    signs,summary,kept = row_checks(market,results)
    check_groups(results,summary)
    calendar,totals = checks_calendar(results,signs,kept)
    switches(results,signs,kept)
    success = resample(results,calendar)
    arms = [summary["primary","S","first",k,g] for k in DELAYS for g in ["all","long","short"]]
    a,b = totals["primary","S"],totals["primary","O"]
    band = {(r["method"],int(r["lag"]),int(r["edge"])):int(r["aligned"])
            for r in read(waves/"counts.csv") if r["group"]=="all" and r["window"]=="primary"}
    expected_result = dict(count=a["n"]>=600 and min(a["longs"],a["shorts"])>=100,
        half_hour=all(x["right"]*10>=7*x["n"] for x in arms),
        earlier=a["both_lead"]*b["n"]>=b["both_lead"]*a["n"],
        strict=a["both_early"]*b["n"]>=b["both_early"]*a["n"],
        coverage=all(band["S",k,e]>=band["O",k,e] for k in DELAYS for e in [0,59]),
        consistent=success==12)
    outcome = json.loads((results/"decision.json").read_text())
    demand(outcome["checks"]==expected_result and outcome["passed"]==all(expected_result.values())
           and outcome["lower_above_zero"]==success and outcome["comparisons"]==12
           and outcome["old_checks"]==60 and outcome["simulation"],"verdict")
    output(dict(per_mode_rows=5*len(signs),monetary_checks=10*len(signs),summary_groups=len(summary),
           calendar_rows=len(calendar),totals=len(totals),compared_intervals=12,
           positive_lowers=success,repetitions=20000,errors=0),dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
