"""Recheck the minute screen directly from immutable input and price records."""
from collections import Counter,defaultdict
from pathlib import Path
import json
import sys

from paired_impact.independent import read,same
from .audit_envelope import possible,GOALS
from .design import ROOT, BEFORE, inputs, check, dump, verify


def paths(base):
    quality = base/"quality.csv"
    if not quality.exists():
        quality = base/"quality.csv.gz"
    flags = {int(r["t"]):(int(r["flag"]),int(r["mismatches"])>0) for r in read(quality)}
    marks = {}
    for r in read(base/"quotes.csv.gz"):
        t,k = int(r["t"]),int(r["lag"])
        a,b = int(r["entry"]),int(r["end"])
        rule = int(r["pre_sec"])<0 and 300<=int(r["hit_sec"])<1800
        end = ((b>a)-(b<a)) if a and b else 0
        initial = int(r["first_side"]) if a else 0
        marks[t,k] = (end,end,initial,initial if rule else 0,*flags[t])
    return marks


def rows(old,market):
    if old:
        day = paths(ROOT.parent/"onset_clock/market")
        cash = paths(BEFORE/"early/market")
        for r in read(ROOT.parent/"onset_clock/locked/selected.csv"):
            yield int(r["t"]),r["window"],"registered",r["clock"],int(r["direction"]),day
        for r in read(BEFORE/"early/locked/roster.csv.gz"):
            for name in ["F","S"]:
                if r["take_"+name]=="True":
                    yield int(r["t"]),r["window"],"registered",name,int(r[name]),cash
    else:
        q = paths(market)
        replay = {int(r["t"]):int(r["R"]) for r in read(ROOT/"locked/refresh.csv.gz")}
        for r in read(ROOT/"locked/calls.csv"):
            t = int(r["t"])
            for name in ["W","P","R"]:
                d = replay[t] if name=="R" else int(r[name])
                if d:
                    yield t,r["window"],r["clock"],name,d,q


def run(folder,results,dest,market=None):
    verify("FILTER_CODE","TRANSFER_CODE","LOCK")
    old = market is None
    p,_ = inputs(folder)
    groups,seen = defaultdict(Counter),set()
    affected = {(int(r["t"]),int(r["lag"]),r["method"],r["metric"]):r
                for r in read(results/"affected.csv.gz")}
    periods = {"primary":"2023-12_2026-06","recent":"2026-06_2026-12"}
    n = nc = over = error = impact = 0
    for t,w,clock,name,d,prices in rows(old,market):
        n += 1
        k = (t-1638316800000)//60000
        data = p[k:k+37].tolist()
        for lag in ([180,210,270,360,390] if old else [390] if name=="R" else
                    [90,180,210,270,330,360,390]):
            seen.add((t,lag))
            nc += 1
            actual = prices[t,lag]
            flag,local = actual[-2:]
            unknown,*cap = possible(data,int(p[k-1,3]),d,lag)
            for metric,side,hi in zip(GOALS,actual[:4],cap,strict=True):
                if hi<0:
                    continue
                reached = int(d==side)
                exceeds = int(reached>hi)
                exceeds_adjusted = int(exceeds and not local)
                impact += int(exceeds or local)
                over += exceeds
                error += exceeds_adjusted
                r = dict(n=1,unknown=unknown,local=int(local),flag=flag,exceed=exceeds,
                         observed=reached,possible=hi,adjusted=int(hi or local),
                         any_flag=int(hi or local or flag),violation=exceeds_adjusted)
                if exceeds or local:
                    row = affected.pop((t,lag,name,metric))
                    check(row["window"]==(periods[w] if old else w) and row["clock"]==clock,
                          "exception window")
                    same("d",row["d"],d)
                    for col,v in r.items():
                        if col!="n":
                            same(col,row[col],v)
                for tag in ("all","long" if d==1 else "short"):
                    groups[w,clock,lag,name,metric,tag].update(r)
    ng = len(groups)
    targets = {}
    for row in read(results/"summary.csv"):
        key = row["window"],row["clock"],int(row["lag"]),row["method"],row["metric"],row["group"]
        w,clock,lag,name,goal,tag = key
        g = groups.pop(key)
        def keep(c):
            return next(j for j in range(g["n"],-1,-1) if 7*j<=10*c)
        g.update(max_keep=keep(g["adjusted"]),slack=g["adjusted"]-g["observed"],
                 gap_to_70=max(0,(7*g["n"]+9)//10-g["adjusted"]))
        for col,v in g.items():
            same(col,row[col],v)
        if tag=="all" and lag in (180,360):
            k = (w,clock,name,goal)
            targets.setdefault(k,[]).append((keep(g["possible"]),keep(g["adjusted"]),keep(g["any_flag"])))
    check(not groups and not affected,"missing bounds")
    if old:
        for r in read(results/"policies.csv"):
            w = r["window"]
            months = 30 if w=="primary" else 6
            for goal in GOALS:
                ref = min(z[0] for z in targets[w,"registered",r["method"],goal])
                same("keep",r[goal+"_kept_upper"],ref)
                same("monthly",r[goal+"_monthly_upper"],ref/months)
                same("reject",r[goal+"_ruled_out"],int(ref<months*20))
    revision = json.loads((results/"verification.json").read_text())
    check(revision["remaining_violations"]==error and revision["raw_exceeded"]==over,
          "wrong exception count")
    rows_out = []
    for (w,c,m,goal),values in sorted(targets.items()):
        x,y,z = (min(v[i] for v in values) for i in range(3))
        check(len(values)==2 and x<=y<=z,"clock caps")
        rows_out.append(dict(window=w,clock=c,method=m,metric=goal,original=x,adjusted=y,
                             flag_stress=z,needed=600 if w=="primary" else 120))
    report = dict(votes=n,schedules=nc,unique_receipts=len(seen),checked_groups=ng,affected=impact,
                  raw_exceeded=over,remaining_violations=error,legacy=old,paired=rows_out)
    dump(report,dest)
    print({k:v for k,v in report.items() if k!="paired"})


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
