"""Offline read-only checks. Default mode needs the standard library only."""
from bisect import bisect_right
from collections import Counter,defaultdict
import csv
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
OLD=HERE.parent/"onset_clock"
PINS={"onset_clock":"f3256b5ea68750bb0528e70ba5a1e56c72245aeeec23ca1cd146ed8211532076",
      "ny_close":"ec29b04c6b0a6aeca5a285d7c7593e854192e0f64ef96c21bd1f1416c38df595"}


def require(ok,message):
    if not ok:
        raise ValueError(message)


def digest(file):
    h=sha256()
    with file.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def files(index):
    seen=set()
    for row in index.read_text().splitlines():
        key,name=row.split()
        path=(index.parent/name).resolve()
        require(index.parent in path.parents and name not in seen and digest(path)==key,name)
        seen.add(name)
    require(seen,index.name)
    return seen


def manifests():
    all_names=files(HERE/"REVIEW.sha256")
    stages=[p for p in HERE.glob("*.sha256") if p.name!="REVIEW.sha256"]
    staged=set()
    for p in stages:
        staged.update(files(p))
    require(staged|{p.name for p in stages}|{"README.md","REPLAY.md"}==all_names,"stage coverage")
    for name,expected in PINS.items():
        ref=HERE.parent/name/"REVIEW.sha256"
        require(digest(ref)==expected,"upstream manifest "+name)
        files(ref)
    print("verified",len(all_names),"RG22 files and",len(stages),"stage manifests")


def rows(path):
    with (gzip.open(path,"rt") if path.suffix==".gz" else path.open()) as f:
        yield from csv.DictReader(f)


def check_possible(calls):
    # Verify the pointwise oracle with no numerical packages or new downloads.
    # The enclosure and tie resolution themselves are rebuilt in audit_millis.
    extra={int(r["t"]):r for r in rows(HERE/"millis-ticks/counts.csv")}
    bounds=defaultdict(Counter)
    pool=list(rows(HERE/"timing-lock.csv"))
    for e,v,t in zip(rows(HERE/"millis-cover/envelopes.csv"),pool,calls,strict=True):
        require(t==int(e["t"])==int(v["t"]),"enclosure calendar")
        small,big=int(e["grid_min"]),int(e["grid_max"])
        lo,hi=int(e["cover_min"]),int(e["cover_max"])
        require(lo<=small<=big<=hi,"nested interval")
        use=lo<0<=small or big<=0<hi
        require(use==bool(int(e["need_ticks"])),"residual list")
        x,y=small,big
        if use:
            row=extra.pop(t)
            x,y=int(row["low"]),int(row["high"])
            require(lo<=x<=small<=big<=y<=hi,"trade resolution")
        w,signals=calls[t]
        for name,d in {**signals,"X_on_Z":int(v["X_on_Z_sent"])}.items():
            if not d:
                continue
            sec=(small<0 if d<0 else big>0)
            ms=(x<0 if d<0 else y>0)
            for group in ("all","long" if d>0 else "short"):
                bounds[w,name,group].update(n=1,per_alert_sec=sec,per_alert_ms=ms,extra=ms-sec,unreachable=not ms)
    require(not extra and len(bounds)==42,"subsecond scope")
    for r in rows(HERE/"millis-results/ceiling.csv"):
        key=r["window"],r["method"],r["group"]
        z=bounds.pop(key)
        z["need"]=(z["n"]*7+9)//10
        z["shortfall"]=max(0,z["need"]-z["per_alert_ms"])
        z["keep_individual"]=min(z["n"],z["per_alert_ms"]*10//7)
        require(all(int(r[k])==val for k,val in z.items()),key)
        if key[:2]==("primary","Z"):
            print("Z direction-only hindsight ceiling",key[2],z["per_alert_ms"],"/",z["n"])
    require(not bounds,"unread ceiling rows")


def main_numbers():
    """Recompute primary, timing and baseline numbers directly from the older quote file."""
    calls={}
    for a,b in zip(rows(HERE/"locked/calls.csv"),rows(HERE/"timing-lock.csv"),strict=True):
        t=int(a["t"])
        require(a["t"]==b["t"] and a["window"]==b["window"] and t not in calls,"calendar")
        arms={k:int(b[k+"_sent"]) for k in ("Z","O","F","U")}
        arms["X"]=int(a["X_sent"])
        arms["B_on_X"]=int(a["B_raw"]) if arms["X"] else 0
        calls[t]=(a["window"],arms)
    check_possible(calls)
    terms=list(rows(OLD/"settlements.csv"))
    events=[int(x["event_ms"]) for x in terms]
    amounts=[Decimal(x["mark"])*Decimal(x["rate"])*100 for x in terms]
    expected={(t,l) for t in calls for l in (180,360)}
    totals=defaultdict(Counter)
    for v in rows(OLD/"market/quotes.csv.gz"):
        t,l=int(v["t"]),int(v["lag"])
        if t not in calls or l not in (180,360):
            continue
        expected.remove((t,l))
        w,arms=calls[t]
        p,q,a,b,side,hit,pre=(int(v[k]) for k in "entry end entry_ms end_ms first_side hit_sec pre_sec".split())
        require(p>0 and q>0 and b>a,"missing price")
        charge=sum(amounts[bisect_right(events,a):bisect_right(events,b)],Decimal(0))
        for method,d in arms.items():
            if not d:
                continue
            net=10000*d*(q-p-charge)
            count=dict(n=1,right=(q-p)*d>0,first=d==side,opposite=-d==side,untied=bool(side),
                       lead=pre<0 and 300<=hit<1800 and d==side,joint=d==side and (q-p)*d>0,
                       net=(net-7*(p+q))/p,stress=(net-15*(p+q))/p)
            for group in ("all","long" if d>0 else "short"):
                totals[w,method,l,group].update(count)
    require(len(totals)==72 and not expected and len(calls)==1701,"alert completeness")
    for period in ("primary","recent"):
        for name in ("X","Z","O","F","U"):
            for l in (180,360):
                r=totals[period,name,l,"all"]
                print(f"{period:7} {name} {l-60}s   n={r['n']} end={r['right']} "
                      f"first={r['first']} lead={r['lead']} net={r['net']/r['n']:.4f} bp")
    small=json.loads((HERE/"recent.json").read_text())
    for item in small["per_lag"]:
        r=totals["recent","U",item["minutes_after_decision"]*60+60,"all"]
        require(all(r[k]==item[k] for k in ("right","first","opposite")),"public shortcut")
    bound=min(v["first"] for v in small["per_lag"])*10//7
    require(bound==small["fixed_sign_ceiling"]==77,"necessary bound")
    for folder in ("results","timing-results"):
        for r in rows(HERE/folder/"summary.csv"):
            key=r["window"],r["method"],int(r["lag"]),r["group"]
            if key not in totals:
                continue
            computed=totals.pop(key)
            for metric,n in computed.items():
                if metric in ("net","stress"):
                    n=n/computed["n"]
                require(abs(float(n)-float(r[metric]))<1e-9,(key,metric))
    require(not totals,"unverified core summaries")


def full():
    """Re-evaluate all fixed alerts, timing, bootstrap tests, capacity and the second tables."""
    from . import (grade,compare,waves,ceiling,audit_grade,audit_compare,timing,audit_timing,
                   timing_grade,timing_compare,timing_waves,audit_timing_grade,audit_timing_comparison,
                   distance,seconds_grade,audit_seconds_grade)
    with TemporaryDirectory() as name:
        target=Path(name)
        grade.run(target/"results")
        compare.run(target/"results",target/"comparison")
        waves.run(target/"coverage")
        ceiling.run(target/"results",target/"limits.csv")
        audit_grade.run(target/"grade-check.json")
        audit_compare.run(target/"comparison-check.json")
        timing.run(target/"timing-lock.csv")
        audit_timing.run(target/"timing-lock.csv",target/"timing-check.json")
        part=target/"timing-results"
        timing_grade.run(part)
        timing_compare.run(part)
        timing_waves.run(part)
        audit_timing_grade.run(target/"timing-grade-check.json")
        audit_timing_comparison.run(target/"timing-comparison-check.json")
        distance.run(target/"distance")
        market=HERE/"seconds-market"
        seconds_grade.run(market,target/"seconds-results")
        audit_seconds_grade.run(market,target/"seconds-results",target/"seconds-grade-check.json")
        actual={str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()}
        planned=set()
        for label in ("RESULTS","CONTRASTS","TIMING_LOCK","TIMING_RESULTS","TIMING_CHECKS",
                      "DISTANCE_RESULTS","RECEIPT_RESULTS"):
            planned.update(files(HERE/(label+".sha256")))
        planned.update(["grade-check.json","comparison-check.json","seconds-grade-check.json"])
        require(actual==planned,actual^planned)
        for item in actual:
            a,b=target/item,HERE/item
            if a.suffix==".gz":
                with gzip.open(a) as x,gzip.open(b) as y:
                    require(x.read()==y.read(),item)
            else:
                require(digest(a)==digest(b),item)
        print("Reproduced",len(actual),"result files offline")


def book():
    from .book import tables,verify_workbook
    audit=verify_workbook(HERE/"RG22.xlsx",tables(HERE))
    require(audit==json.loads((HERE/"book-check.json").read_text()),"workbook result")
    print(audit)


if __name__=="__main__":
    require(sys.argv[1:] in ([],["full"],["book"]),"use review [full|book]")
    manifests()
    main_numbers()
    if sys.argv[1:]==["full"]:
        full()
    if sys.argv[1:]==["book"]:
        book()
    print("PASS")
