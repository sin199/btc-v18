"""Independent chronological grading, fixed-point returns and count-weighted month blocks."""
from bisect import bisect_right
from collections import Counter,defaultdict
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from statistics import median
import json
import math
import sys
import numpy as np

from .audit_grade import rows
from .base import HERE,OLD,verify,previous,dump,check

PRICES=HERE/"rank-market"
TEST=HERE/"rank-results"
MATCH=HERE/"rank-lock/decisions.csv.gz"
T0=1701388800000
MINUTE=60000
STEPS="raw rejected passed local merged Z matched unmatched controls".split()
BOTH={-1:"short",1:"long",0:"all"}
SPLIT="2026-06"
CAL=[f"{2023+i//12}-{i%12+1:02d}" for i in range(11,47)]
CASH="gross funding net stress fade_gross fade_funding fade_net fade_stress".split()
KEYS="priced charged right fade_priced fade_charged fade_right flat missing day_mismatch suspect agree silent".split()


def require_row(r,expected):
    check(set(r)==set(expected),("keys",set(r)^set(expected)))
    for k,v in expected.items():
        if v is None:
            ok=r[k]==""
        elif isinstance(v,str):
            ok=r[k]==v
        elif isinstance(v,(int,np.integer)):
            ok=Decimal(r[k])==int(v)
        else:
            ok=math.isclose(float(r[k]),v,rel_tol=1e-12,abs_tol=1e-10)
        check(ok,(k,r[k],v))


def cash(x,y,side,coupon):
    if not x or not y or not side:
        return [0,0,0,None,None,None,None]
    move=side*(y-x)
    fee=side*coupon if coupon is not None else 0
    def result(toll):
        return ((move-fee)*10000-(x+y)*toll)/x
    return [1,int(coupon is not None),int(move>0),move*10000/x,fee*10000/x,result(7),result(15)]


def scalar(pair,t,lag,sign,fade,invalid,events,coupons):
    offset=(t-T0)//60000+lag//60
    flags=False
    day=False
    mark={}
    for label,pos in (("entry",offset),("end",offset+30)):
        flags|=bool(pair["suspect"][pos])
        day|=invalid[pos//1440]
        ms=int(pair["delay"][pos])
        mark[label+"_ms"]=T0+pos*MINUTE+ms if ms<=9999 else 0
        mark[label]=int(pair["price"][pos]) if ms<=9999 else 0
    s,e=mark["entry_ms"],mark["end_ms"]
    x,y=mark["entry"],mark["end"]
    missing=not x or not y
    at=bisect_right(events,e)-1
    value=None
    if not missing and at>=0 and events[at]>s:
        check(at==0 or events[at-1]<=s,"multiperiod")
        value=coupons[at]
    mark.update(missing=int(missing),flat=int(bool(x and x==y)),fade60=fade,
                suspect=int(flags),day_mismatch=int(day),agree=int(sign==fade),silent=int(fade==0))
    for prefix,d in (("",sign),("fade_",fade)):
        for k,v in zip(("priced","charged","right","gross","funding","net","stress"),cash(x,y,d,value),strict=True):
            mark[prefix+k]=v
    return mark


def ledger():
    with np.load(PRICES/"first.npz",allow_pickle=False) as data:
        pair=dict(data)
    invalid=[r["records"]!=r["candle_trades"] for r in rows(PRICES/"days.csv")]
    events=[]
    coupons=[]
    for r in rows(OLD/"settlements.csv"):
        events.append(int(r["event_ms"]))
        coupons.append(float(Decimal(r["mark"])*Decimal(r["rate"])*100))
    check(events==sorted(set(events)),"event sequence")
    controls={int(r["control"]) for r in rows(MATCH) if r["status"]=="matched"}
    monthly=defaultdict(Counter)
    available={}
    paired={}
    calls=0
    for row,bench in zip(rows(MATCH),rows(PRICES/"baseline.csv.gz"),strict=True):
        t=int(row["t"])
        sign=int(row["side"])
        ref=int(bench["fade60"])
        month=datetime.fromtimestamp(t//1000,tz=timezone.utc).strftime("%Y-%m")
        w="primary" if month<SPLIT else "recent"
        check(bench["t"]==row["t"] and w==row["window"] and month in CAL,"calendar")
        groups=["raw"]
        if row["passed"]=="1":
            groups+=["passed","matched" if row["status"]=="matched" else "unmatched"]
        else:
            groups.append("rejected")
            if t in controls:
                groups.append("controls")
        groups.extend(key for key in ["local","merged","Z"] if row[key]=="1")
        for lag in (180,360):
            mark=scalar(pair,t,lag,sign,ref,invalid,events,coupons)
            part=dict(n=1)
            part.update({k:mark[k] or 0 for k in KEYS+CASH})
            for stage in groups:
                monthly[lag,month,sign,stage].update(part)
            if t in controls:
                available[lag,t]=(mark,month,sign,row["block"],row["clocks"])
            if "matched" in groups:
                c=int(row["control"])
                q,cm,cs,cb,cc=available.pop((lag,c))
                check((sign,row["block"],row["clocks"])==(cs,cb,cc),"control key")
                e={k:row[k] for k in "window block side clocks t control local merged Z".split()}
                e.update(month=month,lag=lag,c_month=cm,gap_minutes=(t-c)//MINUTE,
                         difference=mark["right"]-q["right"])
                e.update(mark)
                e.update({"c_"+k:v for k,v in q.items()})
                paired[t,lag]=e
            calls+=1
    check(not available and len(paired)==4386 and calls==366038,"exhaustive scoring")
    return monthly,paired,calls


def tables(monthly):
    counts=Counter()
    for name in ("stages","calendar"):
        stored={}
        for r in rows(TEST/(name+".csv")):
            label=r["window"] if name=="stages" else r["month"]
            k=(label,int(r["lag"]),r["stage"],r["side"])
            check(k not in stored,"duplicate stage key")
            stored[k]=r
        for w,months in (("primary",CAL[:30]),("recent",CAL[30:])):
            groups={m:[m] for m in months} if name=="calendar" else {w:months}
            for label,chosen in groups.items():
                for lag in (180,360):
                    for stage in STEPS:
                        for s,side in BOTH.items():
                            row=stored.pop((label,lag,stage,side))
                            c=Counter()
                            for m in chosen:
                                for d in ([s] if s else [1,-1]):
                                    c.update(monthly[lag,m,d,stage])
                            info=dict(window=w,lag=lag,stage=stage,side=side,n=c["n"])
                            if name=="calendar":
                                info["month"]=label
                            info.update({k:c[k] for k in KEYS})
                            for k in CASH:
                                n=c["fade_priced" if k.startswith("fade_") else "priced"]
                                info[k]=c[k]/n if n else None
                            info["right_rate"]=c["right"]/c["n"] if c["n"] else None
                            info["fade_rate"]=c["fade_right"]/c["n"] if c["n"] else None
                            require_row(row,info)
                            counts[name]+=1
        check(not stored,"extra aggregate")
    return counts


def bounds(sample,weights):
    totals=Counter(v["month"] for v in sample)
    gain=Counter()
    for r in sample:
        gain[r["month"]]+=r["difference"]
    ratios=[]
    for n,g in weights@np.array([[totals[m],gain[m]] for m in CAL[:30]],dtype=np.int64):
        if n:
            ratios.append(int(g)/int(n))
    ratios.sort()
    def interpolate(p):
        rank=(len(ratios)-1)*p
        a,b=math.floor(rank),math.ceil(rank)
        return ratios[a]+(rank-a)*(ratios[b]-ratios[a])
    return dict(resamples=len(ratios),empty=len(weights)-len(ratios),
                lo=interpolate(1/160),hi=interpolate(159/160))


def matched(records):
    copy=records.copy()
    for row in rows(TEST/"pairs.csv.gz"):
        require_row(row,copy.pop((int(row["t"]),int(row["lag"]))))
    check(not copy,"absent detail")
    rng=np.random.default_rng(221231)
    weights=np.stack([np.bincount(rng.choice(30,30),minlength=30) for _ in range(20000)])
    stored={(r["window"],int(r["lag"]),r["side"]):r for r in rows(TEST/"paired.csv")}
    positive=0
    for w in ("primary","recent"):
        for lag in (180,360):
            for side,name in BOTH.items():
                g=[r for r in records.values() if r["lag"]==lag and r["window"]==w and
                   (not side or int(r["side"])==side)]
                n=len(g)
                tally=Counter((r["right"],r["c_right"]) for r in g)
                gap=[r["gap_minutes"] for r in g]
                probe=dict(window=w,lag=lag,side=name,n=n,only_passed=tally[1,0],only_control=tally[0,1],
                           both=tally[1,1],neither=tally[0,0],delta=(tally[1,0]-tally[0,1])/n,
                           gap_min=min(gap),gap_median=median(gap),gap_max=max(gap),
                           cross_month=sum(r["month"]!=r["c_month"] for r in g),
                           lo=None,hi=None,resamples=None,empty=None)
                for p in ("","c_"):
                    for k in KEYS:
                        probe[p+k]=sum(r[p+k] for r in g)
                    for k in CASH:
                        good=[r[p+k] for r in g if r[p+k] is not None]
                        probe[p+k]=math.fsum(good)/len(good) if good else None
                    probe[p+"rate"]=probe[p+"right"]/n
                if w=="primary" and side:
                    probe.update(bounds(g,weights))
                    positive+=int(probe["lo"]>0)
                require_row(stored.pop((w,lag,name)),probe)
    check(not stored and sum(1 for _ in rows(TEST/"paired.csv"))==12,"pair groups")
    check(json.loads((TEST/"facts.json").read_text())==dict(stamps=183019,cases=366038,pairs=2193,
          prior_cells=24,tests=4,positive_lower=positive,consistent=positive==4,resamples=20000,seed=221231,
          coverage=.9875),"primary gate")
    return positive


def run(output):
    verify("PAIR_DESIGN","PAIR_LOCK","PAIR_ASSIGNMENT_AUDIT","PAIR_MARKET","PAIR_RESULTS")
    previous("settlements.csv")
    monthly,records,count=ledger()
    checks=tables(monthly)
    above=matched(records)
    summary=dict(scored=count,cost_evaluations=2*count,detail=len(records),**checks,paired=12,
                 intervals=4,samples_each=20000,positive_lower=above,errors=0)
    dump(summary,output)
    print(summary)


if __name__=="__main__":
    run(Path(sys.argv[1]))
