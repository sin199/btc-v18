"""Prove the size bound without an optimizer. Work with capacities, not selected times."""
from collections import Counter
from pathlib import Path
import sys

from paired_impact.independent import read, same
from .design import ROOT, dump, check


def feasible(n,both,split,fast,slow,zero):
    if n>both+split+fast+slow+zero:
        return False
    q = (7*n+9)//10
    k = min(both,q)
    need = q-k
    # At most k labels can serve both quotas. Each residual unit needs its own time.
    # Use the single-side categories first. Opposite labels can meet only one deficit.
    return (k+2*need<=n and max(0,need-fast)+max(0,need-slow)<=split)


def maximum(bounds):
    return next(n for n in range(sum(bounds),-1,-1) if feasible(n,*bounds))


def reference(r):
    if int(r["entry"])==0:
        return (0,0,0)
    u = int(r["end"])
    delta = (u-int(r["entry"])) if u else 0
    sign = int(r["first_side"])
    ready = int(r["pre_sec"])==-1 and 300<=int(r["hit_sec"])<1800
    return (int(delta>0)-int(delta<0),sign,sign if ready else 0)


def audit(market,results,dest):
    quotes = {(int(r["t"]),int(r["lag"])):reference(r)
              for r in read(market/"quotes.csv.gz") if r["lag"] in ("180","360")}
    expected = Counter()
    for r in read(ROOT/"locked/calls.csv"):
        a,b = (quotes.pop((int(r["t"]),lag)) for lag in (180,360))
        for goal,x,y in zip(("end","touch","advance"),a,b,strict=True):
            key = "neither"
            if x and y:
                key = "same" if x==y else "opposed"
            elif x:
                key = "fast_only"
            elif y:
                key = "slow_only"
            expected[r["window"],r["clock"],goal,key] += 1
    seen = set()
    for row in read(results):
        key = row["window"],row["clock"],row["target"]
        check(key not in seen,"repeat")
        seen.add(key)
        counts = []
        for name in ("same","opposed","fast_only","slow_only","neither"):
            actual = expected.pop((*key,name),0)
            same(name,row[name],actual)
            counts.append(actual)
        n = maximum(counts)
        k = {"primary":30,"recent":6}[row["window"]]
        for col,x in dict(upper=n,required=k*20,months=k,slots=sum(counts),
                          monthly_upper=n/k,feasible=int(n>=k*20)).items():
            same(col,row[col],x)
    check(not quotes and not expected and len(seen)==12,"exhaustive check")
    dump(dict(goals=len(seen),mismatches=0,method="integer quota counts"),dest)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
