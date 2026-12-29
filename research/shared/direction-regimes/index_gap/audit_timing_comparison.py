"""Rebuild counts from raw path facts and the pre-scoring lock, not the summary tables."""
from bisect import bisect_left
from collections import Counter,defaultdict
from datetime import datetime,timezone
import json
from pathlib import Path
import sys

import numpy as np
from .base import HERE,OLD,WAVES,verify,dump,check,previous,digest
from .audit_grade import rows,compare
from .audit_timing_grade import TEST,KEYS


def intervals(clock):
    raw={(int(p["t"]),int(p["lag"])):p for p in rows(OLD/"market/quotes.csv.gz")
         if int(p["t"]) in clock and int(p["lag"]) in (180,360)}
    fields=("right","first","untied","joint","lead","conditional_first")
    rng=np.random.default_rng(221230)
    report=list(rows(TEST/"paired.csv"))
    by_key={(r["window"],int(r["lag"]),r["metric"],r["reference"]):r for r in report}
    check(len(report)==len(by_key)==240,"intervals")
    family=passed=invalid=0
    for w,y,m,size in (("primary",2023,12,30),("recent",2026,6,6)):
        sample=rng.choice(size,size=(20000,size))
        for lag in (180,360):
            scores={k:np.zeros((size,6),dtype=np.int64) for k in KEYS}
            for t,rec in clock.items():
                if rec["window"]!=w:
                    continue
                date=datetime.fromtimestamp(t/1000,timezone.utc)
                pos=12*(date.year-y)+date.month-m
                q=raw[t,lag]
                sign=int(q["first_side"])
                dx=int(q["end"])-int(q["entry"])
                early=int(q["pre_sec"])<0 and 300<=int(q["hit_sec"])<1800
                check(0<=pos<size,"wrong month")
                for name in KEYS:
                    d=int(rec[name+"_sent"])
                    if d==0 and not (name in ("fade60","X_on_Z","long","short") and int(rec["Z_sent"])):
                        continue
                    end=d*dx>0
                    first=sign*d==1
                    scores[name][pos]+=[end,first,sign!=0,first and end,first and early,1]
            seen={}
            for name,counts in scores.items():
                matrix=np.vstack([counts.sum(axis=0),counts[sample].sum(axis=1)])
                for j,field in enumerate(fields):
                    n=matrix[:,2] if j==5 else matrix[:,5]
                    h=matrix[:,1 if j==5 else j]
                    seen[name,field]=np.divide(h,n,where=n>0,out=np.full(20001,np.nan))
            for field in fields:
                for ref in ("level",*(k for k in KEYS if k!="Z")):
                    result=by_key.pop((w,lag,field,ref))
                    primary=w=="primary" and ref in ("O","F") and field in ("right","first")
                    alpha=.05/16 if primary else .025
                    z=seen["Z",field]
                    other=seen.get((ref,field),np.zeros(20001))
                    effect=z-other
                    sorted_values=np.sort(effect[1:])
                    bad=int(np.isnan(sorted_values).sum())
                    def interp(p):
                        if bad:
                            return None
                        x=(len(sorted_values)-1)*p
                        return sorted_values[int(x)]+(x-int(x))*(sorted_values[int(x)+1]-sorted_values[int(x)])
                    low=interp(alpha)
                    compare(result,dict(estimate=effect[0],z_rate=z[0],other_rate=other[0],low=low,
                                        high=interp(1-alpha),confidence=1-2*alpha,primary=primary,
                                        usable=20000-bad),(w,lag,field,ref))
                    invalid+=bad
                    family+=int(primary)
                    passed+=int(primary and low is not None and low>0)
    info=dict(draws=20000,seed=221230,tests=len(report),adjusted=family,
              positive_lower=passed,invalid_draws=invalid)
    check(not by_key and info==json.loads((TEST/"contrasts.json").read_text()),"family decision")
    return info


def coverage(clock):
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","denominator")
    denominator=json.loads((HERE/"wave-check.json").read_text())
    events=defaultdict(list)
    for r in rows(WAVES):
        if r["window"] not in ("primary","recent"):
            continue
        events[r["window"]].append((int(r["touch"]),int(r["side"])))
    pairs={(v["window"],int(v["lag"]),int(v["edge"]),int(v["t"])):v for v in rows(TEST/"links.csv.gz")}
    size=len(pairs)
    check(size==sum(1 for _ in rows(TEST/"links.csv.gz"))==denominator["matched_times"],"matched times")
    expected=defaultdict(Counter)
    for w,a in events.items():
        times=[t for t,d in a]
        check(len(times)==denominator[w] and all(j-i>=3600000 for i,j in zip(times,times[1:])),"wave spacing")
        for l in (180,360):
            for edge in (0,59):
                found={}
                for t,v in clock.items():
                    if v["window"]!=w:
                        continue
                    delta=t+(l-edge)*1000
                    i=bisect_left(times,delta+300000)
                    if i==len(times) or times[i]>delta+1800000:
                        continue
                    check(i not in found,"overlapping reminders")
                    link=pairs.pop((w,l,edge,t))
                    check(int(link["touch"])==a[i][0] and int(link["side"])==a[i][1] and
                          all(v[k+"_sent"]==link[k] for k in KEYS) and v["Z_reason"]==link["Z_reason"],
                          "decision and event mismatch")
                    found[i]=v
                for i,(_,side) in enumerate(a):
                    v=found.get(i)
                    for k in KEYS:
                        d=int(v[k+"_sent"]) if v else 0
                        label=("outside" if not v else "aligned" if d==side else
                               "opposite" if d else "silent")
                        for g in ("all","up" if side==1 else "down"):
                            expected[w,l,edge,k,g][label]+=1
    count=len(expected)
    for r in rows(TEST/"coverage.csv"):
        key=(r["window"],int(r["lag"]),int(r["edge"]),r["method"],r["group"])
        c=expected.pop(key)
        n=sum(c.values())
        cells={j:c[j] for j in ("outside","aligned","opposite","silent")}
        compare(r,dict(**cells,total=n,possible=n-c["outside"],missed=n-c["aligned"],recall=c["aligned"]/n),key)
    check(count==240 and not expected and not pairs,"coverage")
    return dict(waves={k:len(v) for k,v in events.items()},wave_tables=count,links=size)


def run(dest):
    verify("TIMING_RESULTS","TIMING_LOCK","CHECKS")
    previous("market/quotes.csv.gz")
    clock={int(k["t"]):k for k in rows(HERE/"timing-lock.csv")}
    check(len(clock)==1701,"timing calendar")
    info=dict(**intervals(clock),**coverage(clock),errors=0)
    dump(info,dest)
    print(info)


if __name__=="__main__":
    run(Path(sys.argv[1]))
