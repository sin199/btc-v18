"""Independent scalar time-only bounds and integer optimizer, including every era."""
from collections import Counter, defaultdict
from pathlib import Path
import sys

from paired_impact.independent import read, same
from .audit_envelope import possible
from .audit_limits import reference
from .limits import optimal
from .design import ROOT, START, M, inputs, check, dump, verify
from .history.calls import load_perp, START as ORIGIN


def bucket(a,b):
    if a & b:
        return 0
    if a and b:
        return 1
    if a:
        return 2
    return 3 if b else 4


def collect(path,grid,origin):
    observed = {(int(r["t"]),int(r["lag"])):reference(r) for r in read(path/"market/quotes.csv.gz")
                if r["lag"] in {"180","360"}}
    quality = {int(r["t"]):r for r in read(path/"market/quality.csv")}
    counts = defaultdict(Counter)
    n = 0
    for row in read(path/"locked/calls.csv"):
        t = int(row["t"])
        j = (t-origin)//M
        bars = grid[j:j+37].tolist()
        prior = int(grid[j-1,3])
        q = quality.pop(t)
        flag = int(q["flag"])
        raw,minute = [],[]
        for lag in (180,360):
            raw.append(observed.pop((t,lag)))
            minute.append({d:possible(bars,prior,d,lag)[2:] for d in (-1,1)})
        for i,name in enumerate(("end","touch","advance")):
            key = row.get("window","earlier"),row["clock"],name
            legal = [{s for s in d if d[s][i]} for d in minute]
            truth = [{r[i]}-{0} for r in raw]
            stress = [{1,-1},{1,-1}] if flag else legal
            exceeded = any(r-b for r,b in zip(truth,legal,strict=True))
            a = counts[key]
            a.update(slots=1,minute_breaches=int(exceeded),flagged=flag,
                     outside_local=int(exceeded and int(q["mismatches"])==0),
                     available_fast=int(bool(legal[0])),available_slow=int(bool(legal[1])))
            for label,pair in (("minute",legal),("flag",stress),("raw",truth)):
                a[label,bucket(*pair)] += 1
        n += 1
    check(not quality and not observed,"unused rows")
    return n,counts


def run(current,earlier,folder,dest):
    verify("CAPACITY_CODE","MARKET","HISTORY_MARKET")
    p,_ = inputs(current)
    n,results = collect(ROOT,p,START)
    m,extra = collect(ROOT/"history",load_perp(earlier),ORIGIN)
    check(not set(results).intersection(extra) and n==1564 and m==1000,"distinct calendars")
    results.update(extra)
    original = {(r["window"],r["clock"],r["target"]):int(r["upper"])
                for r in read(ROOT/"limits.csv")}
    bad = 0
    for row in read(folder/"summary.csv"):
        k = row["window"],row["clock"],row["target"]
        counts = results.pop(k)
        months = {"primary":30,"recent":6,"earlier":23}[k[0]]
        nreq = months*20
        q = (nreq*7+9)//10
        computed = dict(months=months,required=nreq,min_each=q,min_both=2*q-nreq)
        for f in ("available_fast","available_slow","slots","minute_breaches","flagged","outside_local"):
            computed[f] = counts[f]
        for i,name in enumerate(("same","split","fast_only","slow_only","neither")):
            computed[name] = counts["minute",i]
        for label in ("minute","flag","raw"):
            cap = optimal([counts[label,j] for j in range(5)])
            computed[label+"_cap"] = cap
            if label!="flag":
                computed[label+"_per_month"] = cap/months
                computed[label+"_reject"] = int(cap<nreq)
        if k[0]!="earlier":
            check(original.pop(k)==computed["raw_cap"],"old upper bound")
        for f,v in computed.items():
            same(f,row[f],v)
        bad += counts["outside_local"]
    check(not results and not original,"incomplete calendar check")
    record = dict(scheduled=n+m,sets=(n+m)*6,rows=18,independent_optimizations=54,
                  outside_local=bad,comparison_errors=0)
    dump(record,dest)
    print(record)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
