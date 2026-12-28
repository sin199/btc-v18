"""Cross-check price directions, cost and missed events without the ranking or scoring functions."""
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import json
import sys
import numpy as np

from ..independent import Funding, read, same, demand, output, HOME, buckets, month, verify_files
from ..early.audit_result import WINDOWS, quote, check_groups
from ..audit_stats import bounds
from .audit_market import mapping

ROOT = HOME/"contrast"
LAGS = (180,360)
ARMS = ("N","NF","NO","S","F")


def lookup():
    verify_files(ROOT, "LOCK")
    signals = {}
    previous = HOME/"early"
    verify_files(previous, "LOCK")
    # F was not reranked. Its rank reasons live in the original candidate table.
    archived = read(previous/"locked/candidates.csv.gz")
    for r, old in zip(read(ROOT/"locked/ranks.csv.gz"), archived, strict=True):
        t,w = int(r["t"]),r["window"]
        demand(r["t"] == old["t"] and r["window"] == old["window"], "candidate alignment")
        for m in ARMS:
            source = r if m[0]=="N" else old
            chosen = source["reason_"+m[0]] == "send"
            demand(chosen == (r["take_"+m[0]]=="True"), "send flag")
            if chosen:
                signals[m,t] = (w,int(r[m[-1]]))
    return signals


def books(prices, flags, signals, dest):
    summary, keep = defaultdict(Counter), {}
    fund = Funding()
    for mode,file in [("first","ledger"),("aggressive","active")]:
        pending = {(m,t,k) for m,t in signals for k in LAGS}
        for r in read(dest/(file+".csv.gz")):
            m,t,k = r["method"],int(r["t"]),int(r["lag"])
            pending.remove((m,t,k))
            w,d = signals[m,t]
            demand((r["window"],int(r["d"]),r["mode"],r["clock"]) == (w,d,mode,"K"), "event id")
            values = quote(prices[t,k],d,mode=="first",fund)
            values["flag"] = flags[t,]["flag"]
            for field in r.keys()-{"method","t","lag","window","clock","mode","d"}:
                same((m,t,k,field),r[field],values[field])
            for name in buckets(d):
                summary[w,m,mode,k,name].update({f:y for f,y in values.items() if y is not None})
            if mode=="first":
                keep[m,t,k] = values
        demand(not pending,"incomplete book")
    check_groups(dest, summary)
    return keep, summary


def months(signals, keep, dest):
    by_month = {(w,m,s):Counter() for w in WINDOWS for m in ARMS for s in WINDOWS[w]}
    groups = defaultdict(Counter)
    for (m,t),(w,d) in signals.items():
        row = by_month[w,m,month(t)]
        row.update(n=1,longs=int(d==1),shorts=int(d==-1))
        for k in LAGS:
            values = keep[m,t,k]
            for key in ("right","first_correct"):
                row[f"{key}_{k}"] += values[key]
            if m in ("N","S"):
                tag = "common" if ("S",t) in signals and ("N",t) in signals else "new" if m=="N" else "removed"
                if tag!="common" or m=="N":
                    groups[w,k,tag].update({f:v for f,v in values.items() if v is not None})
        for name in ("first_correct","right","lead","early"):
            row["both_"+name] += int(all(keep[m,t,k][name] for k in LAGS))
    rest = set(by_month)
    for r in read(dest/"monthly.csv"):
        key = r["window"],r["method"],r["month"]
        rest.remove(key)
        for f,v in by_month[key].items():
            same((key,f), r[f], v)
    demand(not rest, "month coverage")
    total = {}
    for r in read(dest/"frequency.csv"):
        w,m = r["window"],r["method"]
        items = [by_month[w,m,s] for s in WINDOWS[w]]
        n = [q["n"] for q in items]
        qualified = [q["n"]>0 and min(q["right_180"],q["right_360"])*10>=q["n"]*7 for q in items]
        values = sum(items,Counter())
        total[w,m] = values
        extras = dict(months=len(n),per_month=sum(n)/len(n),minimum=min(n),maximum=max(n),
            median=median(n), empty=n.count(0), at_least_20=sum(j>=20 for j in n), both_70=sum(qualified),
            both_70_and_20=sum(b and j>=20 for b,j in zip(qualified,n,strict=True)))
        for f in r.keys()-{"window","method"}:
            same((w,m,f),r[f],extras.get(f,values[f]))
    demand(len(total)==len(WINDOWS)*len(ARMS), "frequency rows")
    for r in read(dest/"turnover.csv"):
        key = r["window"],int(r["lag"]),r["group"]
        counts = groups.pop(key)
        for f in r.keys()-{"window","lag","group"}:
            same((key,f),r[f],counts[f] if f!="net_bp" else counts[f]/counts["priced"] if counts["priced"] else None)
    demand(not groups,"turnover")
    return by_month,total


def intervals(monthly, dest):
    indices = np.random.default_rng(28122625).integers(30,size=(20000,30))
    metrics = ["first_correct_180","first_correct_360","both_lead"]
    pending = {(m,f) for m in ["S","F"] for f in metrics}
    def rate(m,f):
        def count(field):
            a = np.asarray([monthly["primary",m,s][field] for s in WINDOWS["primary"]])
            return np.r_[a.sum(),a[indices].sum(axis=1)]
        den = count("n")
        return count(f)/np.where(den,den,np.nan)
    good = 0
    for r in read(dest/"intervals.csv"):
        m,f = r["reference"],r["metric"]
        pending.remove((m,f))
        a,b = rate("N",f),rate(m,f)
        delta = a-b
        empty = int(sum(~np.isfinite(delta[1:])))
        lo,hi = (None,None) if empty else bounds(delta[1:],.05/12)
        good += int(not empty and lo>0)
        for k,v in dict(N=a[0],control=b[0],delta=delta[0],empty=empty,lower=lo,upper=hi).items():
            same((m,f,k),r[k],v)
    demand(not pending,"interval coverage")
    return good


def waves(signals, dest):
    events = defaultdict(list)
    for r in read(HOME.parent/"premium/market/waves.csv.gz"):
        if r["window"] in WINDOWS:
            events[r["window"]].append((int(r["touch"]),int(r["side"])))
    matched = {}
    for w,seq in events.items():
        ts = [t for t,d in seq]
        for m in ARMS:
            choices = [(t,d) for (a,t),(b,d) in signals.items() if (a,b)==(m,w)]
            for lag in LAGS:
                for edge in (0,59):
                    # Reverse search from each received alert to the next wave at least five minutes away.
                    result = {}
                    for t,d in choices:
                        ref = t+(lag-edge)*1000
                        j = bisect_left(ts,ref+300000)
                        if j<len(ts) and ts[j]<=ref+1800000:
                            demand(j not in result,"duplicate wave")
                            result[j] = d
                    for name,side in [("all",0),("up",1),("down",-1)]:
                        count = Counter()
                        for j,(_,y) in enumerate(seq):
                            if side and y!=side:
                                continue
                            count["total"] += 1
                            kind = ("absent" if j not in result else "no_direction" if not result[j]
                                    else "aligned" if result[j]==y else "opposite")
                            count[kind] += 1
                        count["missed"] = count["total"]-count["aligned"]
                        count["recall"] = count["aligned"]/count["total"]
                        matched[w,m,lag,edge,name] = count
    seen = set(matched)
    for r in read(dest/"waves.csv"):
        key = r["window"],r["method"],int(r["lag"]),int(r["edge"]),r["group"]
        seen.remove(key)
        for field in r.keys()-{"window","method","lag","edge","group"}:
            same((key,field),r[field],matched[key][field])
    demand(not seen, "all waves")
    return matched


def compare_proxy(signals, prices, labels, path):
    saved = {int(r["t"]):r for r in read(labels)}
    checks = defaultdict(Counter)
    for (m,t),(w,d) in signals.items():
        if m not in ["N","S","F"]:
            continue
        r = saved[t]
        for k,col in [(180,"fast"),(360,"slow")]:
            q = prices[t,k]
            side = q["first_side"] if q["pre_sec"]<0 and 300<=q["hit_sec"]<1800 else 0
            valid = r["valid"]=="True"
            checks[w,m,k].update(n=1,unavailable=int(not valid),comparable=int(valid),
                 changed=int(valid and side!=int(r[col])),no_price=int(q["entry"]==0))
    for r in read(path):
        g = checks.pop((r["window"],r["method"],int(r["lag"])))
        for f,n in g.items():
            same(f,r[f],n)
    demand(not checks,"all proxy tables")


def run(market, labels, comparison, results, dest):
    prices = mapping(market/"quotes.csv.gz",["t","lag"])
    flags = mapping(market/"quality.csv.gz",["t"])
    signals = lookup()
    compare_proxy(signals, prices, labels, comparison)
    keep, stats = books(prices, flags, signals, results)
    monthly,total = months(signals, keep, results)
    positive = intervals(monthly,results)
    hits = waves(signals,results)
    n,s = [total["primary",m] for m in ("N","S")]
    checks = dict(frequency=min(n["longs"],n["shorts"])>=100 and n["n"]>=600,
        accuracy=all(10*values["right"]>=7*values["n"] for (w,m,r,k,g),values in stats.items()
                     if (w,m,r)==("primary","N","first")),
        intervals=positive==6, strict=n["both_early"]*s["n"]>=s["both_early"]*n["n"],
        coverage=all(hits["primary","N",lag,edge,"all"]["aligned"]>=hits["primary","S",lag,edge,"all"]["aligned"]
                     for lag in LAGS for edge in (0,59)))
    decision = dict(checks=checks,passed=all(checks.values()),simulation=True,positive_lowers=positive)
    demand(decision == json.loads((results/"decision.json").read_text()),"verdict")
    output(dict(checked_money_rows=len(keep)*2, sides=len(stats), months=len(monthly), wave_groups=len(hits),
                draws=20000, positive=positive, errors=0, passed=decision["passed"]),dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
