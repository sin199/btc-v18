"""Decimal replay and direct calendar resampling. No grade or quote generation imports."""
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
import json
import sys
import numpy as np

from paired_impact.independent import read, same
from paired_impact.contrast.audit_market import mapping
from ..audit_comparison import quantile
from ..design import check, dump, verify
from .sources import HERE

COSTS = ["gross_bp","net_bp","stress_bp"]
GOALS = ["end_ok","first_ok","lead_ok"]


def per_row(q,sign,flag):
    x,y = q["entry"],q["end"]
    d = sign
    outcome = (int(y>x)-int(y<x)) if x and y else 0
    target = q["first_side"] if x else 0
    touched = d and d==target
    ok = bool(target and q["pre_sec"]<0 and 300<=q["hit_sec"]<1800)
    priced = bool(x and y and d)
    paid = [None]*3
    if priced:
        paid = [(Decimal(d*10000*(y-x))-c*(x+y))/x for c in (0,7,15)]
    flags = dict(n=1,sent=d!=0,up=d>0,down=d<0,priced=priced,end_ok=d and d==outcome,
                 first_ok=touched,opposite=d*target<0,unresolved=d and not target,
                 available=ok,lead_ok=ok and touched,lead_wrong=ok and d*target<0,
                 lead_silent=ok and d==0,missed=ok and not touched,outside=not ok,
                 positive=priced and paid[1]>0,positive15=priced and paid[2]>0,
                 pre_move=q["pre_sec"]!=-1,flag=flag)
    return outcome,target,{a:int(b) for a,b in flags.items()},dict(zip(COSTS,paid,strict=True))


def check_table(table,groups):
    n = 0
    for r in read(table):
        key = (r["clock"],int(r["lag"]),r["method"],r["period"],r["group"],r.get("month"))
        values = groups.pop(key)
        for f,v in values.items():
            if f not in COSTS:
                same(f,r[f],v)
        for f in COSTS:
            same(f,r[f],float(values[f]/values["priced"]) if values["priced"] else None)
        for f in GOALS:
            same(f,r[f+"_per_sent"],values[f]/values["sent"] if values["sent"] else None)
        nfirst = values["first_ok"]+values["opposite"]
        same("conditional",r["conditional"],values["first_ok"]/nfirst if nfirst else None)
        n += 1
    return n


def intervals(path,cells,denom):
    info = {(int(x["lag"]),x["metric"],x["reference"]):x for x in read(path)}
    months = sorted(denom)
    check(len(months)==23 and sum(denom.values())==500 and len(info)==42,"expected comparisons")
    draws = np.random.default_rng(21451).integers(0,23,size=460000).reshape(20000,23)
    n = 2*np.array([denom[m] for m in months])[draws].sum(1)
    for k in (180,360):
        for goal in GOALS:
            point,boot = {},{}
            rivals = ["short","trend50","long","coin"]
            for name in ["fade50","earlier_clock",*rivals]:
                values = np.array([cells[k,goal,name,m] for m in months],dtype=np.int64)
                point[name] = values.sum()/1000
                boot[name] = values[draws].sum(1)/n
            point["level"],boot["level"] = 0,0
            point["best_same"] = max(point[x] for x in rivals)
            boot["best_same"] = np.maximum.reduce([boot[x] for x in rivals])
            for ref in ("level","best_same","earlier_clock",*rivals):
                row = info.pop((k,goal,ref))
                hist = boot["fade50"]-boot[ref]
                for col,value in dict(days=500,estimate=point["fade50"]-point[ref],
                                      low=quantile(hist,.025),high=quantile(hist,.975)).items():
                    same(col,row[col],value)
    check(not info,"untested interval")


def run(market,folder,dest):
    verify("HISTORY_LOCK","HISTORY_GRADE_CODE","HISTORY_PRICE_CHECK")
    inspect(market,folder,dest)


def inspect(market,folder,dest):
    quotes = mapping(market/"quotes.csv.gz",["t","lag"])
    quality = {int(r["t"]):int(r["flag"]) for r in read(market/"quality.csv")}
    ledger = {(int(r["t"]),int(r["lag"]),r["method"]):r for r in read(folder/"ledger.csv.gz")}
    nominations = list(read(HERE/"locked/calls.csv"))
    denom,cells,totals = Counter(),Counter(),defaultdict(Counter)
    for r in nominations:
        t,clock,day,ref = int(r["t"]),r["clock"],r["day"],int(r["side"])
        flag = quality.pop(t)
        if clock=="15:50":
            denom[day[:7]] += 1
        for k in (180,360):
            q = quotes.pop((t,k))
            for name,d in dict(fade50=ref,trend50=-ref,long=abs(ref),short=-abs(ref)).items():
                ledger_row = ledger.pop((t,k,name))
                check(ledger_row["day"]==day and ledger_row["clock"]==clock and
                      ledger_row["month"]==day[:7] and int(ledger_row["d"])==d,"roster")
                end,first,flags,cost = per_row(q,d,flag)
                for col,v in dict(**flags,truth=end,first=first,**cost).items():
                    if col!="n":
                        same(col,ledger_row[col],float(v) if isinstance(v,Decimal) else v)
                groups = [("monthly","all",day[:7])]
                for year in ("all",day[:4]):
                    groups.append((year,"all",None))
                    if d:
                        groups.append((year,"long" if d==1 else "short",None))
                    if not flag:
                        groups.append((year,"clean",None))
                for key in groups:
                    counter = totals[clock,k,name,*key]
                    counter.update(flags)
                    counter.update({a:b for a,b in cost.items() if b is not None})
                if clock=="15:50":
                    for f,eligible in zip(GOALS,(bool(end),bool(first),flags["available"]),strict=True):
                        cells[k,f,name,day[:7]] += 2*flags[f]
                        if name=="fade50":
                            cells[k,f,"coin",day[:7]] += int(bool(d) and eligible)
                elif name=="fade50":
                    for f in GOALS:
                        cells[k,f,"earlier_clock",day[:7]] += 2*flags[f]
    check(not ledger and not quotes and not quality and len(nominations)==1000,"records")
    chosen = [totals["15:50",k,"fade50","all","all",None] for k in (180,360)]
    sides = [totals["15:50",k,"fade50","all",s,None] for k in (180,360) for s in ("long","short")]
    quantity = sum(bool(int(r["side"])) for r in nominations if r["clock"]=="15:50")
    minimum = min(group["sent"] for group in sides)
    verdict = dict(months=23,issued=quantity,rate=quantity/23,minimum_side=minimum,
                   min_required=460,side_required=77,quantity=quantity>=460,sides=minimum>=77,
                   endpoint=all(v["end_ok"]>=(7*v["sent"]+9)//10 for v in sides),
                   first_touch=all(v["first_ok"]>=(7*quantity+9)//10 for v in chosen))
    verdict["passed_counts"] = all(verdict[k] for k in ("quantity","sides","endpoint","first_touch"))
    check(json.loads((folder/"targets.json").read_text())==verdict,"eligibility criteria")
    n = check_table(folder/"summary.csv",totals)
    m = check_table(folder/"monthly.csv",totals)
    check(not totals and m==368,"groups not covered")
    intervals(folder/"comparison.csv",cells,denom)
    report = dict(records=8000,summary=n,monthly=m,comparisons=42,draws=20000,errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
