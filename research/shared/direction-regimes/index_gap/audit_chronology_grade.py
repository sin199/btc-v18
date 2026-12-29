"""Independent replay from clock-level membership, decimal funding, time inversion and monthly weights."""
from bisect import bisect_left,bisect_right
from collections import Counter,defaultdict
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from statistics import median
import json
import math
import sys

import numpy as np

from .base import HERE,OLD,WAVES,check,digest,dump,previous,verify
from .audit_grade import rows
from .audit_rank_grade import T0,CAL,KEYS,CASH,require_row
from .audit_chronology_lock import independent

MARKET=HERE/"rank-market"
RESULTS=HERE/"chronology-results"
SIDES=("long","short","all")
METHODS=("P","Q","P60","Q60","U")
WAITS=(180,360)


def price(grid,at):
    row,rem=divmod(at-T0,60000)
    check(not rem and 0<=row<len(grid["delay"]),"minute")
    ms=int(grid["delay"][row])
    return ((at+ms,int(grid["price"][row])) if ms<10000 else (0,0))


def quote(meta,lag,base,grid,abnormal,times,flows):
    t=meta["t"]
    begin=t+1000*lag
    finish=begin+1800000
    a,x=price(grid,begin)
    b,y=price(grid,finish)
    side=meta["side"]
    month=datetime.fromtimestamp(t//1000,timezone.utc).strftime("%Y-%m")
    result=dict(meta,entry_ms=a,entry=x,end_ms=b,end=y,missing=int(not x or not y),
                flat=int(x!=0 and x==y),lag=lag,month=month,fade60=base,agree=int(side==base),
                silent=int(base==0),suspect=int(any(grid["suspect"][(s-T0)//60000] for s in (begin,finish))),
                day_mismatch=int(any((s-T0)//86400000 in abnormal for s in (begin,finish))))
    for sign,prefix in [(side,""),(base,"fade_")]:
        available=bool(x and y and sign)
        coupons=flows[bisect_right(times,a):bisect_right(times,b)] if available else []
        z=dict(priced=int(available),charged=int(bool(coupons)),right=int(available and sign*(y-x)>0))
        if available:
            # Quote and historical cash flow per BTC, then convert back to basis points.
            initial=Decimal(x)/100
            final=Decimal(y)/100
            total=initial+final
            move=(final-initial)*sign
            fee=sum(coupons,Decimal(0))*sign
            z.update(gross=float(10000*move/initial),funding=float(10000*fee/initial),
                     net=float((10000*(move-fee)-7*total)/initial),
                     stress=float((10000*(move-fee)-15*total)/initial))
        else:
            z.update(gross=None,funding=None,net=None,stress=None)
        result.update({prefix+k:v for k,v in z.items()})
    return result


def price_check(rebuilt):
    ref={}
    for z in rows(MARKET/"baseline.csv.gz"):
        t=int(z["t"])
        if t in rebuilt:
            ref[t]=int(z["fade60"])
    with np.load(MARKET/"first.npz",allow_pickle=False) as raw:
        grid=dict(raw)
    abnormal={i for i,z in enumerate(rows(MARKET/"days.csv")) if z["records"]!=z["candle_trades"]}
    fees=list(rows(OLD/"settlements.csv"))
    times=[int(f["event_ms"]) for f in fees]
    flows=[Decimal(f["mark"])*Decimal(f["rate"]) for f in fees]
    expected={(t,lag):quote(meta,lag,ref[t],grid,abnormal,times,flows)
              for t,meta in rebuilt.items() for lag in WAITS}
    observed=set()
    for row in rows(RESULTS/"ledger.csv.gz"):
        key=int(row["t"]),int(row["lag"])
        check(key not in observed,"duplicate outcome")
        observed.add(key)
        require_row(row,expected[key])
    check(observed==expected.keys(),"incomplete ledger")
    return expected


def methods(rebuilt):
    arms=defaultdict(dict)
    for t,r in rebuilt.items():
        arms[r["arm"]][t]=r["side"]
        if r["kept"]:
            arms[r["arm"]+"60"][t]=r["side"]
    for v in rows(HERE/"timing-lock.csv"):
        arms["U"][int(v["t"])]=int(v["U_sent"])
    check(arms["P60"]==arms["U"] and set(arms)==set(METHODS),"P60 vs old")
    return arms


def group(items):
    n=len(items)
    z={"n":n}
    z.update({k:sum(v[k] for v in items) for k in KEYS})
    for k in CASH:
        paid=[v[k] for v in items if v[k] is not None]
        z[k]=math.fsum(paid)/len(paid) if paid else None
    z.update(accuracy=z["right"]/n if n else None,baseline=z["fade_right"]/n if n else None)
    return z


def summary(arms,quotes):
    buckets=defaultdict(list)
    partitions={"primary":CAL[:30],"recent":CAL[30:]}
    for method,events in arms.items():
        for t,d in events.items():
            for lag in WAITS:
                line=quotes[t,lag]
                month=line["month"]
                w="primary" if month in CAL[:30] else "recent"
                check(month in partitions[w] and line["window"]==w,"fold")
                for s in ("long" if d==1 else "short","all"):
                    for label in (month,w):
                        buckets[method,label,s,lag].append(line)
    expected={}
    for method in METHODS:
        for w,months in partitions.items():
            for label in [w,*months]:
                for s in SIDES:
                    for lag in WAITS:
                        key=method,label,s,lag
                        target=dict(window=w,lag=lag,side=s,method=method,**group(buckets[key]))
                        if label!=w:
                            target["month"]=label
                        expected[key]=target
    read=set()
    for filename in ["summary.csv","monthly.csv"]:
        for r in rows(RESULTS/filename):
            key=r["method"],r.get("month",r["window"]),r["side"],int(r["lag"])
            check(key not in read,"duplicate summary")
            read.add(key)
            require_row(r,expected[key])
    check(read==expected.keys(),"summary coverage")
    return expected


def linked(arms,quotes):
    g=defaultdict(list)
    for t in arms["Q"]:
        for lag in WAITS:
            q=quotes[t,lag]
            p=quotes[q["anchor"],lag]
            for s in ("all","long" if q["side"]==1 else "short"):
                g[q["window"],lag,s].append((p,q))
    for r in rows(RESULTS/"matched.csv"):
        w,lag,s=r["window"],int(r["lag"]),r["side"]
        items=g.pop((w,lag,s))
        tallies=Counter((p["right"],q["right"]) for p,q in items)
        ps=sum(p["right"] for p,q in items)
        qs=sum(q["right"] for p,q in items)
        result=dict(window=w,lag=lag,side=s,n=len(items),p_right=ps,q_right=qs,
                    both=tallies[1,1],neither=tallies[0,0],p_only=tallies[1,0],q_only=tallies[0,1],
                    kept_both=sum(int(p["kept"] and q["kept"]) for p,q in items),
                    age_median=median((q["t"]-p["t"])//60000 for p,q in items),delta=(qs-ps)/len(items))
        require_row(r,result)
    check(not g,"pairs absent")


def critical(samples,weights):
    totals=[]
    for arm in ("P60","Q60"):
        batches=np.array([[v["n"],v["right"]] for v in samples[arm]],dtype=np.int64)
        totals.append(weights@batches)
    valid=[]
    for (pa,ph),(qa,qh) in zip(*totals,strict=True):
        if pa and qa:
            valid.append(int(qh)/int(qa)-int(ph)/int(pa))
    valid.sort()
    def bound(tail):
        j,u=divmod((len(valid)-1)*tail,160)
        return valid[j] if not u else ((160-u)*valid[j]+u*valid[j+1])/160
    return dict(usable=len(valid),empty=len(weights)-len(valid),lo=bound(1),hi=bound(159))


def contrasts(tables):
    rng=np.random.default_rng(221232)
    weights=np.stack([np.bincount(rng.choice(30,size=30),minlength=30) for _ in range(20000)])
    seen=set()
    positive=0
    for r in rows(RESULTS/"contrasts.csv"):
        w,s,lag=r["window"],r["side"],int(r["lag"])
        check((w,s,lag) not in seen,"contrast key")
        seen.add((w,s,lag))
        a,b=(tables[name,w,s,lag] for name in ("P60","Q60"))
        z=dict(window=w,side=s,lag=lag,p=a["n"],q=b["n"],p_right=a["right"],q_right=b["right"],
               p_rate=a["accuracy"],q_rate=b["accuracy"],delta=b["accuracy"]-a["accuracy"],
               lo=None,hi=None,usable=None,empty=None)
        if w=="primary" and s!="all":
            months={arm:[tables[arm,m,s,lag] for m in CAL[:30]] for arm in ("P60","Q60")}
            z.update(critical(months,weights))
            positive+=int(z["lo"]>0)
        require_row(r,z)
    check(len(seen)==12,"contrast count")
    facts=dict(four_lower_positive=positive==4,above_zero=positive,tests=4,confidence=.9875,
               seed=221232,samples=20000,old_cells=24,old_waves=24)
    for name in ("P60","Q60","U"):
        targets=[tables[name,"primary",s,lag] for s in ["long","short"] for lag in WAITS]
        count=(min(z["n"] for z in targets)>=100 and tables[name,"primary","all",180]["n"]>=600)
        facts[name]=dict(count=count,direction=all(z["accuracy"]>=.7 for z in targets))
    check(json.loads((RESULTS/"facts.json").read_text())==facts,"thresholds")
    return positive


def waves(arms,quotes):
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","waves")
    events=defaultdict(dict)
    for row in rows(WAVES):
        if row["window"] in ("primary","recent"):
            events[row["window"]][int(row["touch"])]=int(row["side"])
    check(sum(map(len,events.values()))==15897,"wave n")
    details={}
    summary={}
    for w,truth in events.items():
        for name in ("P60","Q60","U"):
            for lag in WAITS:
                for edge in (0,59):
                    moments=sorted(truth)
                    lookup={}
                    for t,d in arms[name].items():
                        if quotes[t,lag]["window"]!=w:
                            continue
                        # Invert the clock: for each signal, enumerate future wave minutes.
                        lead0=t+(lag+300-edge)*1000
                        lead1=t+(lag+1800-edge)*1000
                        for instant in moments[bisect_left(moments,lead0):bisect_right(moments,lead1)]:
                            check(instant not in lookup,"two alerts for a single wave")
                            lookup[instant]=d
                            key=(w,name,lag,edge,instant)
                            details[key]=dict(window=w,method=name,lag=lag,edge=edge,touch=instant,
                                              t=t,signal=d,side=truth[instant])
                    for label,v in (("all",0),("up",1),("down",-1)):
                        c=Counter(s*lookup.get(instant,0) for instant,s in truth.items() if not v or s==v)
                        n=sum(c.values())
                        summary[w,name,lag,edge,label]=dict(window=w,method=name,lag=lag,edge=edge,
                            group=label,total=n,aligned=c[1],opposite=c[-1],no_alert=c[0],
                            missed=c[-1]+c[0],recall=c[1]/n)
    count=len(details)
    for file,g,key in [("links.csv.gz",details,"touch"),("coverage.csv",summary,"group")]:
        for r in rows(RESULTS/file):
            index=r["window"],r["method"],int(r["lag"]),int(r["edge"]),int(r[key]) if key=="touch" else r[key]
            require_row(r,g.pop(index))
        check(not g,"absent wave record")
    return count


def run(dest):
    previous("settlements.csv")
    verify("CHRONOLOGY_DESIGN","CHRONOLOGY_INDEPENDENT","CHRONOLOGY_RESULTS","PAIR_MARKET",
           "PAIR_CHECKS","TIMING_LOCK")
    all_calls,_,_=independent()
    arms=methods(all_calls)
    quotes=price_check(all_calls)
    tables=summary(arms,quotes)
    linked(arms,quotes)
    above=contrasts(tables)
    n=waves(arms,quotes)
    audit=dict(records=len(quotes),decimal_costs=len(quotes)*2,summary_and_months=len(tables),
               raw_pairs=len(arms["Q"]),intervals=4,positive_lower=above,draws=20000,
               waves=15897,coverage_tables=72,linked_waves=n,errors=0)
    dump(audit,dest)
    print(audit)


if __name__=="__main__":
    run(Path(sys.argv[1]))
