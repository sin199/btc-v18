"""Scalar receipt and cost checks plus direct calendar resampling for the timing extension."""
from collections import defaultdict,Counter
from pathlib import Path
import json
import sys
import numpy as np
from ..independent import (HOME,OLD,verify_files,Funding,Totals,scored,read,demand,
                           same,month,output)
from ..audit_stats import bounds,attainable

HERE = HOME/"stagger"
CONTROL = ("long","short","last","fade1","move15","fade15","flow5","counter5")
METHODS = ("O",*CONTROL)


def get_quotes(ids,market):
    q,quality = {},{}
    for folder,old in [(OLD/"market",True),(market,False)]:
        for row in read(folder/"quotes.csv.gz"):
            t = int(row["t"])
            if t in ids and old==(ids[t]["clock"]=="K"):
                q[t,int(row["lag"])] = {k:int(v) for k,v in row.items()}
        for row in read(folder/"quality.csv.gz"):
            t = int(row["t"])
            if t in ids and old==(ids[t]["clock"]=="K"):
                quality[t] = int(row["flag"])
    demand(len(q)==5*len(ids)==5*len(quality),"reference completeness")
    return q,quality


def calendar_counts(tab,raw):
    groups = defaultdict(Counter)
    for (t,name,lag),u in raw.items():
        if lag!=180:
            continue
        v = raw[t,name,360]
        sign = u["sign"]
        key = u["window"],u["clock"],name,month(t)
        cell = groups[key]
        for field in ("n","longs","shorts","zero","flag"):
            cell[field] += u[field]
        for when,r in [(180,u),(360,v)]:
            for f in ("right","early","pre_move","flat","missing","priced","funded","positive",
                      "stress_positive","net_bp","stress_bp","gap_path"):
                cell[f+"_"+str(when)] += r[f] or 0
            cell["long_ok_"+str(when)] += r["right"]*(sign==1)
            cell["short_ok_"+str(when)] += r["right"]*(sign==-1)
        cell[["neither","slow_only","fast_only","both_right"][u["right"]*2+v["right"]]] += 1
        cell["both_early"] += u["early"] and v["early"]
        cell[{0:"unresolved",1:"same",-1:"conflict"}[u["truth"]*v["truth"]]] += 1
    found = set()
    labels = ["window","clock","method","month"]
    for row in read(tab/"monthly.csv"):
        key = tuple(row[k] for k in labels)
        demand(key not in found,"duplicate month")
        found.add(key)
        for field in row.keys()-set(labels):
            same((field,key),row[field],groups[key][field])
    demand(len(found)==len(groups)==24*3*len(METHODS),"empty month missing")
    return groups


def compare_bounds(tab,monthly):
    n = 0
    for row in read(tab/"ceilings.csv"):
        tag = row["window"],row["clock"],row["method"]
        sums = Counter()
        for key,count in monthly.items():
            if key[:3]==tag:
                sums.update(count)
        total = sums["n"]
        minimum = 360 if tag[0]=="primary" else 120
        b,l,r = (int(sums[k]) for k in ("both_right","fast_only","slow_only"))
        top = attainable(b,l,r,total)
        cuts = np.arange(1,total+1)
        possible = np.flatnonzero(10*top>=7*cuts)
        have = total>=minimum
        at = minimum+int(np.argmax((top/cuts)[minimum-1:])) if have else None
        wanted = dict(n=total,both_right=b,fast_only=l,slow_only=r,neither=total-l-r-b,
                      max_size_at_70=int(possible[-1]+1) if len(possible) else 0,best_size=at,
                      upper_at_min=top[minimum-1]/minimum if have else None,
                      upper_any=top[at-1]/at if at else None,
                      marginal_bound=min(1,(b+min(l,r))/minimum) if have else None,
                      conflicts=sums["conflict"],unresolved=sums["unresolved"])
        for f,val in wanted.items():
            same((tag,f),row[f],val)
        n += 1
    demand(n==54,"ceiling records")
    return n


def simulate(monthly,folder):
    order = sorted({d for (w,c,m,d) in monthly if w=="primary"})
    demand(len(order)==18,"primary months")
    idx = np.random.default_rng(28122621).choice(18,(20000,18),replace=True)
    def vector(c,m,field):
        return np.array([monthly["primary",c,m,d][field] for d in order])
    def rate(c,m,metric):
        a,n = vector(c,m,metric),vector(c,m,"n")
        total = n[idx].sum(1)
        return a.sum()/n.sum(),a[idx].sum(1)/np.where(total>0,total,np.nan)
    ok = 0
    rows = list(read(folder/"intervals.csv"))
    demand(len(rows)==5,"intervals")
    for row in rows:
        field = row["metric"]
        observed,sample = rate("L","O",field)
        if row["reference"]=="K":
            base,draw = rate("K","O",field)
        else:
            controls = [rate("L",m,field) for m in CONTROL]
            base = max(x for x,y in controls)
            draw = np.vstack([y for x,y in controls]).max(0)
        lost = (~np.isfinite(sample-draw)).sum()
        low,high = bounds(sample-draw,.005) if not lost else (None,None)
        for k,v in dict(L=observed,ref=base,difference=observed-base,empty=lost,
                        lower=low,upper=high).items():
            same((field,k),row[k],v)
        ok += int(not lost and low>0)
    return ok


def run(market,tab,dest):
    verify_files(HOME,"STAGGER")
    verify_files(HOME,"STAGGER_EVENTS")
    votes = {int(r["t"]):r for r in read(HERE/"locked/selected.csv")}
    q,flags = get_quotes(votes,market)
    totals,fund = Totals(),Funding()
    raw,gates,attribute = {},defaultdict(Counter),defaultdict(Counter)
    cols = {"window","clock","method","t","lag"}
    for r in read(tab/"ledger.csv.gz"):
        t,lag,name = int(r["t"]),int(r["lag"]),r["method"]
        v = votes[t]
        d = int(v["direction" if name=="O" else name])
        win,clock = v["window"],v["clock"]
        demand(name in METHODS and r["window"]==win and r["clock"]==clock,"selection")
        for mode in ("aggressive","first"):
            point = scored(q[t,lag],d,mode,flags[t],fund)
            totals.add((win,clock,name,mode,str(lag)),point,d)
        point.update(window=win,clock=clock,sign=d,d=d)
        demand((t,name,lag) not in raw,"repeated line")
        raw[t,name,lag] = point
        for k in r.keys()-cols:
            same((k,t,name,lag),r[k],point[k])
        if lag in (180,360) and name=="O":
            for k,u in point.items():
                if isinstance(u,int):
                    attribute[win,clock,lag][k] += u
            item = attribute[win,clock,lag]
            other = int(v["fade15"])
            item["clipped"] += int(v["outside"])>0
            item["opposed"] += d!=other
            item["better"] += d!=other and point["right"]
            item["worse"] += not point["right"] and other*point["truth"]==1
            if clock=="L" and win=="primary":
                for side in (0,d):
                    gates[lag,side].update(n=1,right=point["right"])
    demand(len(raw)==len(votes)*5*len(METHODS),"ledger")
    for row in read(tab/"signals.csv"):
        cell = attribute.pop((row["window"],row["clock"],int(row["lag"])))
        for k in row.keys()-{"window","clock","lag"}:
            same(k,row[k],cell[k])
    demand(not attribute,"missing group")
    groups = totals.validate(tab/"summary.csv",["window","clock","method","mode","lag"])
    g = calendar_counts(tab,raw)
    n = compare_bounds(tab,g)
    crossed = simulate(g,tab)
    waves = [int(r["aligned"])>int(r["K_aligned"]) for r in read(HERE/"misses/events.csv")
             if r["clock"]=="L" and r["edge"]=="0" and r["window"]=="primary" and r["group"]=="all"]
    demand(len(waves)==2 and len(gates)==6,"coverage")
    checks = dict(frequency=all(r["n"]>=(90 if s else 360) for (l,s),r in gates.items()),
                  direction=all(10*r["right"]>=7*r["n"] for r in gates.values()),
                  intervals=crossed==5,waves=all(waves))
    demand(json.loads((tab/"decision.json").read_text())==
           dict(simulation_only=True,checks=checks,passes_all=all(checks.values())),"decision")
    output(dict(receipts=len(raw),aggressive=len(raw),groups=groups,months=len(g),
                selection_bounds=n,intervals=5,lower_over_zero=crossed,mismatches=0),dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
