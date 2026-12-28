"""Verify paired intervals from the day roster. Sum the sampled months directly."""
from collections import defaultdict
from datetime import datetime, timezone
from math import floor
from pathlib import Path
import sys
import numpy as np

from paired_impact.independent import read, same
from .design import check, dump, verify


def quantile(values,prob):
    values = np.sort(values)
    k = (len(values)-1)*prob
    j = floor(k)
    return float(values[j]+(values[j+1]-values[j])*(k-j))


def interval(table,key,rate,boot,n,source,used,common):
    row = table.pop(key)
    check(row["source"]==source,"candidate identity")
    checks = dict(estimate=float(rate),low=quantile(boot,.025),high=quantile(boot,.975),
                  slots=n,common=used,gain_on_common=common)
    for k,v in checks.items():
        same(k,row[k],v)


def run(folder,comparison,dest):
    verify("SCORE_CODE","LOCK")
    data = defaultdict(dict)
    for r in read(folder/"ledger.csv.gz"):
        k = int(r["lag"])
        if k not in (180,360,390):
            continue
        if r["clock"]=="14:50" and (k==390 or r["method"]!="W"):
            continue
        if k==390 and r["method"] not in ("R","W"):
            continue
        code = r["method"] if r["clock"]=="15:50" else "earlier_clock"
        day = datetime.fromtimestamp(int(r["t"])//1000,timezone.utc).date().isoformat()
        unit = data[(r["window"],k,code)]
        check(day not in unit,"duplicate date")
        def flag(key):
            check(r[key] in ("True","False"),key)
            return int(r[key]=="True")
        # Keep integer half-hit units. A random sign scores only on a scorable path.
        measures = [2*flag(col) for col in ("right","first_correct","lead")]
        fair = [int(int(r["truth"])!=0),flag("decisive"),flag("available_lead")]
        unit[day] = measures+fair+[flag("issued")]
    rows = list(read(comparison))
    table = {(r["window"],int(r["lag"]),r["metric"],r["reference"]):r for r in rows}
    check(len(table)==len(rows)==144,"table grid")
    for window,m in [("primary",30),("recent",6)]:
        rng = np.random.Generator(np.random.PCG64(21450))
        sample = rng.integers(m,size=m*20000).reshape(-1,m)
        for k in (180,360,390):
            dates = sorted(data[(window,k,"W")])
            n = len(dates)
            months = sorted({d[:7] for d in dates})
            code = np.asarray([months.index(d[:7]) for d in dates])
            check(len(months)==m,"month bins")
            denom = 2*np.bincount(code,minlength=m)[sample].sum(axis=1)
            cand = "R" if k==390 else "W"
            rivals = ["W"] if k==390 else ["P","trend15","fade15","fade50","long","short",
                                              "coin","earlier_clock"]
            for j,metric in enumerate(["right","first_correct","lead"]):
                draws = {}
                units = {}
                rates = {}
                used = {}
                for name in [cand]+rivals:
                    mapping = data[window,k,("W" if name=="coin" else name)]
                    check(sorted(mapping)==dates,"date mismatch")
                    units[name] = np.asarray([mapping[d][j+3*(name=="coin")] for d in dates])
                    used[name] = np.asarray([True if name=="coin" else bool(mapping[d][-1])
                                             for d in dates])
                    by_month = np.asarray([units[name][code==u].sum() for u in range(m)])
                    draws[name] = by_month[sample].sum(axis=1)/denom
                    rates[name] = units[name].sum()/(2*n)
                def test(label,difference,dist,amount,common):
                    interval(table,(window,k,metric,label),difference,dist,n,cand,amount,common)
                test("level",rates[cand],draws[cand],n,float(rates[cand]))
                for name in rivals:
                    active = used[cand]&used[name]
                    common = (units[cand]-units[name])[active]
                    test(name,rates[cand]-rates[name],draws[cand]-draws[name],int(active.sum()),
                         float(common.sum()/(2*len(common))) if len(common) else None)
                if k!=390:
                    for label,choices in [("best_same",rivals[:-1]),("best_including_clock",rivals)]:
                        top = max(rates[x] for x in choices)
                        ceiling = np.maximum.reduce([draws[x] for x in choices])
                        test(label,rates[cand]-top,draws[cand]-ceiling,None,None)
    check(not table,"unverified intervals")
    report = dict(seed=21450,months_per_period=[30,6],paired_draws=20000,
                  checked_rows=len(rows),differences=0,unit="calendar slot")
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
