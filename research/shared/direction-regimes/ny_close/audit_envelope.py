"""Scalar independent feasibility scan. Count censoring explicitly and compare every row."""
from collections import Counter,defaultdict
from pathlib import Path
import sys
from paired_impact.independent import read, same
from .design import inputs, ROOT, check, dump, verify

GOALS = ("range_end","end","touch","advance")


def possible(bars,prior,d,delay):
    pos,sec = divmod(delay,60)
    unknown = any(not (0<l<=min(o,c)<=max(o,c)<=h and v>=b>=0 and n>0 and v>0)
                  for o,h,l,c,v,b,n in bars)
    if unknown:
        return [1,1,1,1,-1 if sec else 1]
    first = bars[pos]
    last = bars[pos+30]
    enter = first[2] if d==1 else first[1]
    leave = last[1] if d==1 else last[2]
    wide = int(d*(leave-enter)>0)
    if not sec:
        enter,leave = first[0],last[0]
    end = int((leave-enter)*d>0)
    radius = (enter+499)//500
    reach = early = 0
    for m in range(pos,pos+(31 if sec else 30)):
        _,hi,lo,*_ = bars[m]
        good,other = (hi-enter,enter-lo) if d==1 else (enter-lo,hi-enter)
        if good>=radius:
            reach = 1
            distance = (prior+499)//500
            early = int(m-pos>=5 and all(h-prior<distance and prior-l<distance
                                         for o,h,l,*_ in bars[:pos]))
            break
        if other>=radius and (not sec or pos<m<pos+30):
            break
    return [0,wide,end,reach,(-1 if sec else 1 if prior<=0 else early)]


def run(folder,forecast,dest):
    verify("FILTER_DESIGN","FILTER_CODE","LOCK")
    p,_ = inputs(folder)
    late = {int(r["t"]):int(r["R"]) for r in read(ROOT/"locked/refresh.csv.gz")}
    rows = list(read(forecast/"ceilings.csv.gz"))
    expected = {(int(r["t"]),int(r["lag"]),r["method"]):r for r in rows}
    check(len(rows)==len(expected),"duplicate timing")
    groups = defaultdict(Counter)
    for r in read(ROOT/"locked/calls.csv"):
        t = int(r["t"])
        i = (t-1638316800000)//60000
        bars = p[i:i+37].tolist()
        prior = int(p[i-1,3])
        for lag in (90,180,210,270,330,360,390):
            arms = dict(W=int(r["W"]),P=int(r["P"]))
            if lag==390:
                arms["R"] = late[t]
            for method,d in arms.items():
                if d==0:
                    continue
                ref = expected.pop((t,lag,method))
                check((ref["window"],ref["clock"],int(ref["d"]))==(r["window"],r["clock"],d),
                      "timing or side changed")
                result = possible(bars,prior,d,lag)
                for field,value in zip(("unknown",*GOALS),result,strict=True):
                    same(field,ref[field],value)
                    if field=="unknown" or value<0:
                        continue
                    for tag in ("all","long" if d>0 else "short"):
                        key = r["window"],r["clock"],method,lag,tag,field
                        groups[key].update(n=1,unknown=result[0],upper=value)
    n = len(groups)
    for r in read(forecast/"summary.csv"):
        key = r["window"],r["clock"],r["method"],int(r["lag"]),r["group"],r["metric"]
        y = groups.pop(key)
        target = next(j for j in range(y["n"]+1) if 10*j>=7*y["n"])
        best = next(j for j in range(y["n"],-1,-1) if 7*j<=10*y["upper"])
        y.update(required=target,max_keep=best,min_corrections=max(0,target-y["upper"]),
                 fraction=y["upper"]/y["n"])
        for k,v in y.items():
            same(k,r[k],v)
    check(not expected and not groups,"incomplete grid")
    evidence = dict(rows=len(rows),cells=n,independent_method="scalar chronology",errors=0)
    dump(evidence,dest)
    print(evidence)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
