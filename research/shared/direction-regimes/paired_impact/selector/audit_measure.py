"""Scalar verification of both selector arms. Does not import the selector's pricing or grading."""
from collections import defaultdict,Counter
from pathlib import Path
import json
import sys
import numpy as np
from ..independent import (HOME,OLD,read,verify_files,demand,output,Funding,Totals,
                           same,scored,month)
from ..audit_stats import bounds,attainable

ROOT = HOME/"selector"
METHODS = ["FF","FM","MF","MM"]
KEY = ["window","clock","method"]
FIELDS = ("right_180","right_360","both_early")


def recover(extra):
    selected = {int(r["t"]):r for r in read(ROOT/"locked/roster.csv")}
    inputs = {}
    for group,path in enumerate((OLD/"market",HOME/"stagger/market",extra)):
        meta = {int(r["t"]):int(r["flag"]) for r in read(path/"quality.csv.gz")}
        for r in read(path/"quotes.csv.gz"):
            t = int(r["t"])
            if t not in selected:
                continue
            vote = selected[t]
            index = 2 if vote["kind"]=="only_F" else (0 if vote["clock"]=="K" else 1)
            if index!=group:
                continue
            demand((t,int(r["lag"])) not in inputs,"duplicate price")
            inputs[t,int(r["lag"])] = ({k:int(v) for k,v in r.items()},meta[t])
    demand(len(inputs)==5*len(selected),"receipt count")
    return selected,inputs


def count(key,u,v):
    for field in ("n","longs","shorts","zero","flag"):
        key[field] += u[field]
    for sec,z in [("180",u),("360",v)]:
        for field in ("right","early","pre_move","flat","missing","priced","funded","positive",
                      "stress_positive","net_bp","stress_bp","gap_path"):
            key[field+"_"+sec] += z[field] or 0
        key["long_ok_"+sec] += z["longs"]*z["right"]
        key["short_ok_"+sec] += z["shorts"]*z["right"]
    key[("neither","slow_only","fast_only","both_right")[2*u["right"]+v["right"]]] += 1
    key["both_early"] += u["early"]*v["early"]
    key[{-1:"conflict",0:"unresolved",1:"same"}[u["truth"]*v["truth"]]] += 1


def check_counts(groups,folder):
    found = set()
    totals = defaultdict(Counter)
    for r in read(folder/"monthly.csv"):
        key = tuple(r[k] for k in KEY+["month"])
        demand(key not in found,"duplicate month")
        found.add(key)
        for field in r.keys()-set(KEY)-{"month"}:
            same((key,field),r[field],groups[key][field])
        totals[key[:3]].update(groups[key])
    demand(len(found)==len(groups)==288,"calendar omissions")
    checked = set()
    for r in read(folder/"ceilings.csv"):
        key = tuple(r[k] for k in KEY)
        demand(key not in checked,"duplicate ceiling")
        checked.add(key)
        x = totals[key]
        n = x["n"]
        minimum = 360 if key[0]=="primary" else 120
        b,f,s = [x[z] for z in ("both_right","fast_only","slow_only")]
        numerator = attainable(b,f,s,n)
        den = np.arange(1,n+1)
        meets = den[10*numerator>=7*den]
        at = minimum+int(np.argmax((numerator/den)[minimum-1:])) if n>=minimum else None
        expect = dict(n=n,min_required=minimum,conflicts=x["conflict"],max_size_at_70=int(max(meets,default=0)),best_size=at,
                      upper_at_min=numerator[minimum-1]/minimum if at else None,
                      upper_any=numerator[at-1]/at if at else None,
                      marginal_bound=min(1,(b+min(f,s))/minimum) if at else None)
        for field in r.keys()-set(KEY):
            same((key,field),r[field],expect[field] if field in expect else x[field])
    demand(len(checked)==len(totals)==24,"ceilings")
    return totals


def resample(folder,groups,totals):
    keys = set()
    for r in read(folder/"decomposition.csv"):
        w,c,k = r["window"],r["clock"],r["metric"]
        demand((w,c,k) not in keys and k in FIELDS,"contrast record")
        keys.add((w,c,k))
        rates = {}
        for m in METHODS:
            v = totals[w,c,m]
            rates[m] = v[k]/v["n"]
            same((m,k),r[m],rates[m])
        for name,a,b in [("timing_at_F","MF","FF"),("sign_at_M","MM","MF"),
                         ("sign_at_F","FM","FF"),("timing_at_M","MM","FM"),("total","MM","FF")]:
            same(name,r[name],rates[a]-rates[b])
    demand(len(keys)==18,"attribution rows")
    dates = sorted(set(k[-1] for k in groups if k[0]=="primary"))
    demand(len(dates)==18,"months")
    draw = np.random.default_rng(28122622).choice(len(dates),(20000,len(dates)),replace=True)
    def rate(m,field):
        one = [groups["primary","L",m,d] for d in dates]
        y,n = [np.array([o[k] for o in one]) for k in [field,"n"]]
        den = n[draw].sum(1)
        return y.sum()/n.sum(),y[draw].sum(1)/np.where(den>0,den,np.nan)
    positive = 0
    tested = set()
    for r in read(folder/"intervals.csv"):
        m,k = r["method"],r["metric"]
        demand((m,k) not in tested and r["reference"]=="FF" and m in {"MF","MM"} and k in FIELDS,
               "resampling targets")
        tested.add((m,k))
        raw,a = rate(m,k)
        base,b = rate("FF",k)
        lost = int((~np.isfinite(a-b)).sum())
        lo,hi = bounds(a-b,.05/12) if not lost else (None,None)
        for field,value in dict(rate=raw,ref=base,difference=raw-base,lower=lo,upper=hi,empty=lost).items():
            same((k,m,field),r[field],value)
        positive += int(not lost and lo>0)
    demand(len(tested)==6,"comparison count")
    return int(positive)


def run(extra,folder,out):
    verify_files(ROOT,"CHOICES")
    verify_files(ROOT,"CHECKS")
    verify_files(OLD,"REVIEW")
    verify_files(HOME,"STAGGER_MARKET")
    selected,quotes = recover(extra)
    totals,parts,fund = Totals(),Totals(),Funding()
    days = defaultdict(Counter)
    seen,main,old = set(),{},0
    for r in read(folder/"ledger.csv.gz"):
        m,t,d,lag = r["method"],int(r["t"]),int(r["d"]),int(r["lag"])
        v = selected[t]
        w,c = v["window"],v["clock"]
        demand(m in METHODS and r["window"]==w and r["clock"]==c and v["take_"+m[0]]=="True"
               and int(v[m[1]])==d and lag in (180,210,270,360,390),"locked signs")
        demand((m,t,lag) not in seen,"duplicate ledger")
        seen.add((m,t,lag))
        old += int(m[0]=="M")
        raw,flag = quotes[t,lag]
        for mode in ("aggressive","first"):
            u = scored(raw,d,mode,flag,fund)
            key = w,c,m,mode,str(lag)
            totals.add(key,u,d)
            if mode=="first" and lag in (180,360):
                parts.add(key+(v["kind"],),u,d)
                main[m,t,lag] = u
        for field in r.keys()-set(KEY)-{"t","lag","d"}:
            same((m,t,lag,field),r[field],u[field])
    demand(len(seen)==5*2*(1655+1650) and len(main)==2*2*(1655+1650),"ledger size")
    gates = defaultdict(Counter)
    for (m,t,lag),u in main.items():
        v = selected[t]
        w,c,d = v["window"],v["clock"],int(v[m[1]])
        if lag==180:
            count(days[w,c,m,month(t)],u,main[m,t,360])
        if w=="primary" and c=="L" and m in ("MM","FF"):
            for side in [0,d] if d else [0]:
                gates[m,lag,side].update(n=1,right=u["right"])
    n = totals.validate(folder/"summary.csv",KEY+["mode","lag"])
    z = parts.validate(folder/"signals.csv",KEY+["mode","lag","kind"])
    all_counts = check_counts(days,folder)
    above = resample(folder,days,all_counts)
    targets = {}
    for m in ("MM","FF"):
        cells = [(side,gates[m,l,side]) for l in (180,360) for side in (-1,0,1)]
        targets[m] = dict(volume=all(g["n"]>=(90 if d else 360) for d,g in cells),
                          direction=all(10*g["right"]>=7*g["n"] for d,g in cells))
    result = dict(simulation_only=True,targets=targets,overlap_ledger_checks=old,
                  positive_lower=above,consistent_selection=above==6)
    demand(json.loads((folder/"evidence.json").read_text())==result,"decision")
    output(dict(first=len(seen),aggressive=len(seen),groups=n,overlap_groups=z,
                monthly=len(days),bounds=len(all_counts),attributions=18,comparisons=6,
                lower_over_zero=above,mismatches=0),out)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
