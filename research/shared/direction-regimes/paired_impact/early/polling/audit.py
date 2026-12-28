"""Reverse-match each polled alert to an independent wave and reprice it in decimal."""
from bisect import bisect_left
from collections import defaultdict,Counter
from pathlib import Path
import sys
from ...independent import (read,demand, output,same,month,buckets,Funding,AVERAGES,verify_files,HOME)

D = HOME/"early"
LOCAL = D/"polling"
OPS = ("right","first","lead","early")
BASE = ["window","method","scenario","phase","policy"]


def counters():
    e = defaultdict(list)
    for r in read(HOME.parent/"premium/market/waves.csv.gz"):
        t = int(r["touch"])
        if 1701388800000<=t<1796083200000:
            e["primary" if t<1780272000000 else "recent"].append((t,int(r["side"])))
    demand([len(e["primary"]),len(e["recent"])]==[13418,2479],"denominators")
    den = {(w,g):sum(1 for _,s in rows if not d or s==d) for w,rows in e.items()
           for g,d in [("all",0),("up",1),("down",-1)]}
    return e,den


def validate(rows,store,names):
    n = len(store)
    for r in read(rows):
        k = tuple(r[name] for name in names)
        q = store.pop(k)
        if "recall" in r:
            q["absent"] = q["total"]-q["aligned"]-q["opposite"]
            q["missed"] = q["total"]-q["aligned"]
            q["recall"] = q["aligned"]/q["total"]
        if "sent" in r:
            for label,metric in (("per_received","right"),("first_per_sent","first"),
                                 ("lead_per_sent","lead")):
                q[label] = q[metric]/q["sent"] if q["sent"] else None
            q["per_original"] = q["right"]/q["source"]
            q["monthly"] = q["sent"]/(30 if k[0]=="primary" else 6)
            for f in AVERAGES:
                q[f] = q[f]/q["priced"] if q["priced"] else None
        for name in r.keys()-set(names):
            same((k,name),r[name],q[name])
    demand(not store,str(rows))
    return n


def price(q,d,fund):
    x,y = q["entry"],q["end"]
    b = q["pre_sec"]
    hit,sign = q["hit_sec"],q["first_side"]
    first = int(d==sign and x>0)
    lead = int(first and b==-1 and hit in range(300,1800))
    m = fund.result(q["entry_ms"],x,q["end_ms"],y,d)
    vals = {k:m[k] for k in ["right","missing","priced","flat","funded","event_tied","time_changed",
                              "positive","stress_positive",*AVERAGES]}
    vals.update(first=first,lead=lead,early=lead*m["right"],pre_move=int(b!=-1),
                first_wrong=int(sign==-d and x>0),no_entry=int(not x),
                no_touch=int(x>0 and hit<0),tie=int(hit!=-1 and sign==0),
                first_fast=int(0<=hit<300))
    return vals


def audit(folder,dest):
    verify_files(LOCAL,"LOCK")
    verify_files(LOCAL,"PRICES")
    verify_files(D,"LOCK")
    waves,den = counters()
    schedule = defaultdict(list)
    for r in read(LOCAL/"routes.csv.gz"):
        schedule[int(r["t"])].append(r)
    marks = {(int(q["t"]),int(q["lag"])):{k:int(v) for k,v in q.items()} for q in read(LOCAL/"prices.csv.gz")}
    raw = {(int(r["t"]),r["method"],r["scenario"],r["phase"]):r for r in read(folder/"ledger.csv.gz")}
    expected = len(raw)
    fund = Funding()
    by_group,by_month,alignment,paired = (defaultdict(Counter) for _ in range(4))
    visited = set()
    progress = {}
    units = 0
    for r in read(D/"locked/roster.csv.gz"):
        t,w = int(r["t"]),r["window"]
        gates = schedule.pop(t)
        for method in "SOF":
            if r["take_"+method]!="True":
                continue
            d = int(r[method])
            for s in gates:
                scenario,p,lag = s["scenario"],s["phase"],int(s["lag"])
                ready = t+lag*1000
                v = raw.pop((t,method,scenario,p))
                demand(v["window"]==w and v["month"]==month(t) and int(v["d"])==d and int(v["received"])==ready,
                       "identity")
                demand(all(v[name]==val for name,val in s.items()),"preserve routes")
                q = marks[t,lag]
                vals = price(q,d,fund)
                for name,val in {**q,**vals}.items():
                    same((t,name),v[name],val)
                for strategy in (["batch"] if scenario=="instant" else ["batch","latest","clean"]):
                    units += 1
                    kept = s[strategy]=="True"
                    k = w,method,scenario,p,strategy
                    data = dict(source=1,sent=int(kept),suppressed=int(not kept))
                    if kept:
                        data.update({key:z for key,z in vals.items() if z is not None})
                    else:
                        for metric in ["right","lead","early","pre_move"]:
                            data["suppressed_"+metric] = vals[metric]
                    for g in buckets(d):
                        by_group[k+(g,)].update(data)
                    by_month[k+(month(t),)].update(data)
                    if scenario!="instant":
                        progress[t,w,method,p,strategy,scenario] = kept,lag,vals
                    for e in ("0","59"):
                        for b in ("all","up","down"):
                            alignment[k+(e,b)]["total"] = den[w,b]
                        if not kept:
                            continue
                        low = ready+300000-int(e)*1000
                        i = bisect_left(waves[w],(low,-2))
                        if i>=len(waves[w]) or waves[w][i][0]>low+1500000:
                            continue
                        tick,side = waves[w][i]
                        demand((k,e,tick) not in visited,"duplicate episode")
                        visited.add((k,e,tick))
                        for b in ("all","up" if side==1 else "down"):
                            alignment[k+(e,b)]["aligned" if d==side else "opposite"] += 1
    demand(not raw and not schedule,"unexamined alerts")
    while progress:
        t,w,m,p,policy,_ = next(iter(progress))
        a,old,x = progress.pop((t,w,m,p,policy,"ready"))
        b,new,y = progress.pop((t,w,m,p,policy,"late"))
        c = paired[w,m,p,policy]
        demand(new-old in [0,300],"boundary wait")
        c["source"] += 1
        c["extra_wait"] += int(new>old)
        c[{(True,True):"both_sent",(True,False):"lost",(False,True):"added",
          (False,False):"neither"}[a,b]] += 1
        for metric in OPS:
            if a and x[metric]:
                flag = "retained" if b and y[metric] else "lost"
            elif b and y[metric]:
                flag = "added"
            else:
                continue
            c[metric+"_"+flag] += 1
            if a and b and flag!="retained":
                c[metric+"_"+flag+"_both_sent"] += 1
    output(dict(ledgers=expected,policy_rows=units,
            groups=validate(folder/"summary.csv",by_group,BASE+["group"]),
            calendar=validate(folder/"months.csv",by_month,BASE+["month"]),
            waves=validate(folder/"waves.csv",alignment,BASE+["edge","group"]),
            matched_alerts_across_scenarios=len(visited),
            transitions=validate(folder/"boundaries.csv",paired,["window","method","phase","policy"]),
            errors=0),dest)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
