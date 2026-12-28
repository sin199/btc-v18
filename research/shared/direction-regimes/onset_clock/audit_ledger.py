"""Independently check the published ledgers against the locked votes and public quote table.
No imports from the feature, training, pricing, grading or aggregation modules.
"""
from bisect import bisect_right
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import csv
import gzip
import json
import math
import sys

HERE = Path(__file__).resolve().parent
SIMPLE = ("long","short","last","fade1","move15","fade15","flow5","counter5")
LAGS = (180,210,270,360,390)


def insist(value,context):
    if not value:
        raise ValueError(context)


def rows(file):
    op = gzip.open if file.name.endswith(".gz") else open
    with op(file,"rt",newline="") as f:
        yield from csv.DictReader(f)


def sources():
    for banner in ("DESIGN","LOCK","MEASURE"):
        for line in (HERE/(banner+".sha256")).read_text().splitlines():
            h,path = line.split()
            insist(sha256((HERE/path).read_bytes()).hexdigest()==h,path)
    locked = {}
    triggered = set()
    for r in rows(HERE/"locked/states.csv.gz"):
        m,t,s = r["clock"],int(r["t"]),r["reason"]
        if m=="V":
            triggered.add(t)
        if s not in ("send","cooldown"):
            continue
        code = int(s=="send")
        locked[m,t] = (r["window"],int(r["direction"]),code)
        if m=="K" and code:
            for alt in ("U",*SIMPLE):
                locked[alt,t] = (r["window"],int(r[alt]),code)
    for r in rows(HERE/"locked/selected.csv"):
        key = r["clock"],int(r["t"])
        value = r["window"],int(r["direction"]),1
        if key[0]=="H":
            locked[key] = value
        insist(locked[key]==value,key)
    funding = list(rows(HERE/"settlements.csv"))
    timestamps = [int(r["event_ms"]) for r in funding]
    utc = [int(r["boundary"]) for r in funding]
    dollars = [Decimal(r["rate"])*Decimal(r["mark"]) for r in funding]
    insist(len(dollars)==3288 and timestamps==sorted(set(timestamps)),"fee series")
    return locked,triggered,timestamps,utc,dollars


def fee(x,y,s,u,d,times,hours,dollars,stamp_set):
    """Compute P/L in USDT per BTC, then divide by the entry notional once at the end."""
    if not (x and y and d):
        return dict(priced=False,positive=False,stress_positive=False,event_tied=False,time_changed=False,
                    funded=False,gross_bp=None,funding_bp=None,net_bp=None,stress_bp=None,boundary_net_bp=None)
    k = bisect_right(times,u)-1
    j = bisect_right(hours,u)-1
    settled = k>=0 and times[k]>s
    calendar_paid = j>=0 and hours[j]>s
    a,b = Decimal(x)/100,Decimal(y)/100
    gross = (b-a)*d
    signed = dollars[k]*d if settled else Decimal(0)
    alternate = dollars[j]*d if calendar_paid else Decimal(0)
    costs = (a+b)*Decimal("0.0007")
    net = gross-signed-costs
    heavy = gross-signed-(a+b)*Decimal("0.0015")
    unit = Decimal(10000)/a
    return dict(priced=True,positive=net>0,stress_positive=heavy>0,event_tied=(s in stamp_set or u in stamp_set),
                time_changed=calendar_paid!=settled,funded=settled,gross_bp=gross*unit,
                funding_bp=signed*unit,net_bp=net*unit,stress_bp=heavy*unit,
                boundary_net_bp=(gross-alternate-costs)*unit)


def validate(market,folder,destination):
    locks,volume,times,hours,dollars = sources()
    pool = set(times)
    quote = {(int(q["t"]),int(q["lag"])):{key:int(v) for key,v in q.items()}
             for q in rows(market/"quotes.csv.gz")}
    flags = {int(q["t"]):int(q["flag"]) for q in rows(market/"quality.csv.gz")}
    insist(len(quote)==5*len(flags),"quote rows")
    report = {"max_bp_error":0.0,"missing":{},"changed_fee_timing":{},"tied":{}}
    effect = {}
    for r in rows(HERE/"locked/states.csv.gz"):
        key = "/".join([r["window"],r["clock"],r["reason"]])
        stats = effect.setdefault(key,{"n":0,"score_changed":0,"direction_changed":0})
        stats["n"] += 1
        stats["score_changed"] += r["score"]!=r["score_U"]
        stats["direction_changed"] += r["direction"]!=r["U"]
    report["count_ablation"] = effect
    for source,mode in [("ledger","first"),("wait","wait"),("aggressive","aggressive")]:
        seen = set()
        n_empty = changed = exact = 0
        for row in rows(folder/(source+".csv.gz")):
            t,d,lag = int(row["t"]),int(row["direction"]),int(row["lag"])
            m = row["method"]
            key = m,t,lag
            insist(row["mode"]==mode and key not in seen,key)
            seen.add(key)
            insist(locks[m,t]==(row["window"],d,int(row["used"])),key)
            q = quote[t,lag]
            a,b = "entry","end"
            if mode=="wait":
                a = "wait_entry"
            if mode=="aggressive":
                a,b = ("entry_buy","end_sell") if d>0 else ("entry_sell","end_buy")
            x,y,s,u = q[a],q[b],q[a+"_ms"],q[b+"_ms"]
            missing = not (x and y)
            n_empty += missing
            truth = 0 if missing or x==y else (1 if y>x else -1)
            right = truth==d and d!=0
            values = dict(flag=flags[t],volume_at_t=int(t in volume),entry=x,end=y,entry_ms=s,end_ms=u,
                          wait_s=q["wait_s"],right=right,return_side=truth,flat=not missing and x==y,
                          missing=missing,abstain=d==0)
            values.update(fee(x,y,s,u,d,times,hours,dollars,pool))
            changed += values["time_changed"]
            exact += values["event_tied"]
            if mode=="first":
                earlier,hit,side = (q[k] for k in ("pre_sec","hit_sec","first_side"))
                values.update(pre_sec=earlier,hit_sec=hit,first_side=side,pre_move=earlier!=-1,
                              early=(earlier==-1 and 299<hit<=1799 and d==side and right),
                              tie=side==0 and hit>=0,no_touch=hit==-1,fast=hit in range(300),
                              first_correct=side*d>0,first_opposite=side*d<0)
            for k,v in values.items():
                if v is None:
                    insist(row[k]=="",(key,k))
                elif isinstance(v,Decimal):
                    err = abs(float(row[k])-float(v))
                    if not math.isfinite(err) or err>1e-8:
                        raise ValueError((key,k,v,row[k]))
                    report["max_bp_error"] = max(err,report["max_bp_error"])
                elif str(v)!=row[k]:
                    raise ValueError((key,k,v,row[k]))
        expected = {(m,t,lag) for (m,t),(_,_,sent) in locks.items() for lag in LAGS
                    if mode=="first" or (sent and (mode=="aggressive" or (m=="K" and lag in (180,360))))}
        insist(expected==seen,(mode,len(seen),len(expected)))
        report[mode] = len(seen)
        report["missing"][mode] = n_empty
        report["changed_fee_timing"][mode] = changed
        report["tied"][mode] = exact
    with destination.open("x") as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write("\n")
    print({k:v for k,v in report.items() if k!="count_ablation"})


if __name__=="__main__":
    validate(*map(Path,sys.argv[1:]))
