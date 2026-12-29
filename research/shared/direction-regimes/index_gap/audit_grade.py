"""Independent tables from frozen signs and individual historical quotes. No scoring imports."""
from bisect import bisect_right
from collections import Counter,defaultdict
import csv
from datetime import datetime,timezone
from decimal import Decimal
import gzip
import json
import math
from pathlib import Path
import sys

from .base import HERE,OLD,LAGS,MAIN,previous,check,verify,dump

CASH=["gross","funding","net","stress","active_gross","active_funding","active_net","active_stress"]
BODY="up down right first opposite untied no_hit tie pre_move eligible lead joint joint_lead first_lost recovered flat silent flag priced charged active_priced active_charged coin_end coin_first".split()


def rows(path):
    with (gzip.open(path,"rt") if path.suffix==".gz" else path.open()) as file:
        yield from csv.DictReader(file)


def rebuild():
    answers=defaultdict(dict)
    daily=list(rows(HERE/"restored/calls.csv"))
    for a,b in zip(rows(HERE/"locked/calls.csv"),daily,strict=True):
        t=int(a["t"])
        check(a["t"]==b["t"],"repaired order")
        def issue(label,d):
            check(label not in answers[t],"duplicate method")
            answers[t][label]=int(d)
        for name in "XBD":
            if int(a[name+"_sent"]):
                issue(name,a[name+"_raw"])
            if int(b[name+"_sent"]):
                issue(name+"R",b[name+"_raw"])
        for name in "XB":
            if int(a[name+"_raw"]):
                issue("all"+name,a[name+"_raw"])
        if int(a["X_sent"]):
            for tag in ["old","fade15","trend15","fade60","repair"]:
                issue(tag,a[tag])
            issue("long",1)
            issue("short",-1)
            issue("B_on_X",a["B_raw"])
            issue("D_on_X",a["D_raw"])
            issue("XR_on_X",b["X_raw"])
        if int(a["B_sent"]):
            issue("X_on_B",a["X_raw"])
    return answers


def reprice(q,d,events,amounts,aggressive):
    prefixes=["entry","end"]
    if aggressive:
        prefixes=["entry_buy","end_sell"] if d>0 else ["entry_sell","end_buy"]
    x,y=(int(q[k]) for k in prefixes)
    if not x or not y or not d:
        return dict(priced=0,charged=0,gross=None,funding=None,net=None,stress=None)
    a,b=(int(q[k+"_ms"]) for k in prefixes)
    start=bisect_right(events,a)
    stop=bisect_right(events,b)
    charge=sum(amounts[start:stop],Decimal(0))
    value=Decimal(x)
    revenue=Decimal((y-x)*d)*10000/value
    funding=charge*1000000*d/value
    def after(c):
        return float((Decimal(d)*(y-x-100*charge)*10000-c*(x+y))/value)
    return dict(priced=1,charged=stop-start,gross=float(revenue),funding=float(funding),
                net=after(7),stress=after(15))


def compare(row,metrics,tag):
    for k,value in metrics.items():
        actual=row[k]
        if value is None:
            valid=actual==""
        else:
            valid=bool(actual) and math.isclose(float(actual),value,abs_tol=1e-9,rel_tol=1e-12)
        check(valid,(tag,k,actual,value))


def validate_reports(results,totals,calendar):
    def compare_table(dest,items,key):
        count=0
        for row in rows(dest):
            idx=tuple(row[v] for v in key)
            z=items.pop(idx,Counter())
            n=z["n"]
            checks=dict(n=n)
            for k in BODY:
                checks[k]=z[k]
            for m in CASH:
                base=z["active_priced" if m.startswith("active") else "priced"]
                checks[m]=z[m]/base if base else None
            checks["active_misses"]=n-z["silent"]-z["active_priced"]
            checks["missing"]=n-z["silent"]-z["priced"]
            for k in ("right","first","joint","lead","joint_lead"):
                checks[k+"_rate"]=z[k]/n if n else None
            checks["conditional_first"]=z["first"]/z["untied"] if z["untied"] else None
            compare(row,checks,idx)
            count+=1
        check(not items,"unreported groups")
        return count
    keys=["window","method","lag"]
    total=compare_table(results/"summary.csv",totals,keys+["group"])
    months=compare_table(results/"monthly.csv",calendar,keys+["month"])
    check(months==1368 and total==740,"report dimensions")
    return total,months


def validatedelta(results,marks):
    n=0
    for row in rows(results/"delta.csv"):
        w,l,ref,metric=(row[k] for k in ["window","lag","reference","metric"])
        x=marks[(w,"X",l)]
        y=marks[(w,ref,l)]
        same=x.keys()&y.keys()
        extra=x.keys()-same
        gone=y.keys()-same
        a=sum(z[metric] for z in x.values())
        b=sum(z[metric] for z in y.values())
        gain=sum(x[t][metric]>y[t][metric] for t in same)
        loss=sum(x[t][metric]<y[t][metric] for t in same)
        compare(row,dict(common=len(same),changed=sum(x[t]["d"]!=y[t]["d"] for t in same),
                gain=gain,loss=loss,common_net=gain-loss,only_x=len(extra),only_ref=len(gone),
                only_x_ok=sum(x[t][metric] for t in extra),only_ref_ok=sum(y[t][metric] for t in gone),
                net_count=a-b,x_n=len(x),ref_n=len(y),delta_rate=a/len(x)-b/len(y)),(w,l,ref,metric))
        n+=1
    m=0
    for row in rows(results/"common.csv"):
        w,r=row["window"],row["method"]
        a,b=(marks[(w,r,k)] for k in ("180","360"))
        check(a.keys()==b.keys() and all(a[t]["d"]==b[t]["d"] for t in a),"paired population")
        mode=Counter()
        for t,f in a.items():
            s=b[t]
            for k in ("right","first","lead","joint","joint_lead","eligible"):
                mode["both_"+k]+=f[k] and s[k]
            mode["eligible_same"]+=f["eligible"] and s["eligible"] and f["side"]==s["side"]
            mode["changed_first"]+=f["side"]*s["side"]<0
            mode["first_went_wrong"]+=f["first"] and s["opposite"]
            mode["first_was_wrong"]+=f["opposite"] and s["first"]
        mode["n"]=len(a)
        compare(row,mode,(w,r))
        m+=1
    check((m,n)==(38,160),"all common controls")
    return m,n


def run(dest):
    verify("LOCK","PREDICT_CHECK","RESULTS")
    previous("market/quotes.csv.gz","market/quality.csv.gz","settlements.csv")
    results=HERE/"results"
    fee=list(rows(OLD/"settlements.csv"))
    events=[int(t["event_ms"]) for t in fee]
    amounts=[Decimal(t["mark"])*Decimal(t["rate"]) for t in fee]
    paths={(int(q["t"]),int(q["lag"])):q for q in rows(OLD/"market/quotes.csv.gz")}
    flags={int(q["t"]):int(q["flag"]) for q in rows(OLD/"market/quality.csv.gz")}
    expected={(t,l,k):s for t,z in rebuild().items() for k,s in z.items() for l in LAGS}
    totals=defaultdict(Counter)
    calendar=defaultdict(Counter)
    marks=defaultdict(dict)
    n=len(expected)
    stamps={}
    for r in rows(results/"ledger.csv.gz"):
        t,lag,label=int(r["t"]),int(r["lag"]),r["method"]
        d=expected.pop((t,lag,label))
        if t not in stamps:
            month=datetime.fromtimestamp(t/1000,timezone.utc).strftime("%Y-%m")
            stamps[t]=(month,"primary" if month<"2026-06" else "recent")
        month,w=stamps[t]
        check(d==int(r["d"]) and r["window"]==w and flags[t]==int(r["flag"]),"decision alignment")
        q=paths[(t,lag)]
        for k in ("entry","end","entry_ms","end_ms","hit_sec","first_side","pre_sec"):
            check(q[k]==r[k],k)
        dx=int(q["end"])-int(q["entry"])
        side=int(q["first_side"])
        h=int(q["hit_sec"])
        pre=int(q["pre_sec"])
        e=d*dx>0
        f=side!=0 and side==d
        loss=side!=0 and side==-d
        timely=pre==-1 and 300<=h<1800 and side!=0
        v=dict(right=e,first=f,opposite=loss,untied=side!=0,no_hit=h==-1,tie=h!=-1 and side==0,
               pre_move=pre!=-1,eligible=timely,lead=timely and f,joint=e and f,joint_lead=e and timely and f,
               first_lost=f and not e,recovered=e and loss,flat=dx==0,silent=d==0,up=d==1,down=d==-1,
               flag=flags[t],coin_end=.5 if dx else 0.,coin_first=.5 if side else 0.)
        v.update(reprice(q,d,events,amounts,False))
        v.update({"active_"+k:value for k,value in reprice(q,d,events,amounts,True).items()})
        compare(r,v,(t,label,lag))
        cells=Counter({k:x for k,x in v.items() if x is not None})
        cells["n"]=1
        for name in ("all","long" if d==1 else "short" if d==-1 else None,
                     "clean" if not flags[t] else None):
            if name:
                totals[(w,label,r["lag"],name)].update(cells)
        if lag in MAIN:
            keys=(w,label,r["lag"])
            calendar[(*keys,month)].update(cells)
            marks[keys][t]=dict(d=d,side=side,**{k:v[k] for k in ["first","right","lead","opposite",
                                                              "joint","joint_lead","eligible"]})
    check(not expected,"missing ledger")
    criteria=json.loads((results/"targets.json").read_text())
    by_month=[v["n"] for (w,k,l,_),v in calendar.items() if (w,k,l)==("primary","X","180")]
    a=totals[("primary","X","180","all")]
    end=all(10*totals[("primary","X",k,s)]["right"]>=7*totals[("primary","X",k,s)]["n"]
            for k in ("180","360") for s in ("long","short"))
    first=all(10*totals[("primary","X",k,"all")]["first"]>=7*a["n"] for k in ("180","360"))
    result=dict(sizes={k:a[k] for k in ("n","up","down")},months=30,freq=a["n"]/30,
                minimum=min(by_month) if len(by_month)==30 else 0,maximum=max(by_month),
                at_twenty=sum(x>=20 for x in by_month),size_ok=a["n"]>=600,
                sides_ok=min(a["up"],a["down"])>=100,end_ok=end,first_ok=first)
    result["all_counts_met"]=all(result[k] for k in ("end_ok","first_ok","size_ok","sides_ok"))
    check(criteria==result,"target assessment")
    summaries,months=validate_reports(results,totals,calendar)
    common,changes=validatedelta(results,marks)
    facts=dict(records=n,price_modes=2,decimal_cost_checks=2*n,summary_rows=summaries,months=months,
               intersections=common,substitutions=changes,errors=0)
    dump(facts,dest)
    print(facts)


if __name__=="__main__":
    run(Path(sys.argv[1]))
