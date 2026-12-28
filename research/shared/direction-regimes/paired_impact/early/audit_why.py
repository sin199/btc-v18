"""Verify the opportunity partition before testing direction. Recompute intervals by monthly weights."""
from collections import Counter,defaultdict
from pathlib import Path
import sys
import numpy as np

from ..audit_stats import bounds
from ..independent import demand, read, same, output, month, buckets
from .audit_result import ROOT, WINDOWS


def stage(pair):
    if not all(p["entry"] for p in pair):
        return "no_entry"
    if any(p["pre_sec"]>=0 for p in pair):
        return "already_moved"
    if any(p["hit_sec"] in range(300) for p in pair):
        return "too_fast"
    a,b = pair
    if not a["first_side"] or not b["first_side"]:
        return "ambiguous_or_no_touch"
    return "opportunity" if a["first_side"]==b["first_side"] else "opposite_labels"


def reconciliation(folder,parts):
    rates = {}
    for w in WINDOWS:
        dates = WINDOWS[w]
        n = len(dates)
        count = 20000 if w=="primary" else 0
        weights = np.ones((count+1,n),int)
        if count:
            draw = np.random.default_rng(28122624).choice(n,(count,n),replace=True)
            weights[1:] = np.array([np.bincount(bucket,minlength=n) for bucket in draw])
        for m in "SOF":
            a,r,h = (weights@np.array([parts[w,m,s][k] for s in dates]) for k in
                     ["n","opportunity","both_lead"])
            rates[w,m] = r/a,h/np.where(r>0,r,np.nan),h/a
    expected = {(w,m) for w in WINDOWS for m in "OF"}
    for r in read(folder/"effects.csv"):
        w,m = r["window"],r["reference"]
        expected.remove((w,m))
        q,p,a = rates[w,"S"]
        b,c,f = rates[w,m]
        # Average both attribution paths. This also covers a reversed reference order.
        x = ((p*q-p*b)+(c*q-c*b))/2
        y = a-f-x
        lost = int((~np.isfinite(x[1:])).sum())
        same("change",r["change"],a[0]-f[0])
        same("empty",r["empty"],lost)
        same("draw count",r["resamples"],len(x)-1)
        for k,v in [("timing",x),("conditional_sign",y)]:
            same(k,r[k],float(v[0]) if np.isfinite(v[0]) else None)
            lo,hi = bounds(v[1:],.025) if not lost and len(v)>1 else (None,None)
            same(k,r[k+"_low"],lo)
            same(k,r[k+"_high"],hi)
    demand(not expected,"decomposition")


def check(market,folder,dest):
    q = {(int(r["t"]),int(r["lag"])):{k:int(v) for k,v in r.items()}
         for r in read(market/"quotes.csv.gz") if r["lag"] in ["180","360"]}
    labels = {(int(r["t"]),int(r["lag"])):r for r in read(market/"targets.csv.gz")}
    observed = {(r["method"],int(r["t"])):r for r in read(folder/"each.csv.gz")}
    totals = defaultdict(Counter)
    yearly = defaultdict(Counter)
    proxies = defaultdict(Counter)
    n = len(observed)
    for r in read(ROOT/"locked/roster.csv.gz"):
        t,w = int(r["t"]),r["window"]
        pair = [q[t,k] for k in [180,360]]
        reason = stage(pair)
        valid = reason=="opportunity"
        side = pair[0]["first_side"]
        for m in "SOF":
            if r["take_"+m]!="True":
                continue
            d = int(r[m])
            obs = observed.pop((m,t))
            demand(obs["category"]==reason and obs["window"]==w and int(obs["d"])==d,(m,t))
            both = all(p["entry"] and p["end"] and d*(p["end"]-p["entry"])>0 for p in pair)
            lead = valid and side==d
            flags = dict(opportunity=int(valid),both_lead=int(lead),both_early=int(lead and both),
                  missed_sign=int(valid and side!=d),both_end=int(both),n=1,
                  would_be_up=int(valid and side==1),would_be_down=int(valid and side==-1))
            for k,v in flags.items():
                same((m,t,k),obs[k],v)
            for g in buckets(d):
                s = totals[w,m,g]
                s.update(n=1,both_lead=int(lead),both_early=int(lead and both),
                    wrong=int(valid and not lead),both_end=int(both),
                    opportunity_up=flags["would_be_up"],opportunity_down=flags["would_be_down"])
                s[reason] += 1
            yearly[w,m,month(t)].update(flags)
            for k in [180,360]:
                z = labels[t,k]
                f = int(z["proxy"])
                a = int(z["trade"])
                v = {label:int(z[label]=="True") for label in
                     ("valid_kline","valid_trade","same_minute","before_min","before_trade")}
                proxies[w,m,k].update(n=1,changed=int(f!=a),minute_only=int(f!=0 and a==0),
                      trade_only=int(f==0 and a!=0),direction_conflict=int(f*a<0),
                      proxy_hit=int(f==d),lead=int(a==d),same_minute=v["same_minute"],
                      valid_kline=v["valid_kline"],valid_trade=v["valid_trade"],
                      before_disagreement=int(v["before_min"]!=v["before_trade"]),
                      opening_disagreement=int(v["valid_kline"]!=v["valid_trade"]),
                      after_ten_seconds=int(v["valid_kline"] and not v["valid_trade"]))
    for r in read(folder/"limits.csv"):
        key = r["window"],r["method"],r["group"]
        v = totals.pop(key)
        v["opportunity_rate"] = v["opportunity"]/v["n"]
        v["conditional_rate"] = v["both_lead"]/v["opportunity"] if v["opportunity"] else None
        v["realized_rate"] = v["both_lead"]/v["n"]
        for k in r.keys()-{"window","method","group"}:
            same((key,k),r[k],v[k])
    for r in read(folder/"proxy.csv"):
        key = r["window"],r["method"],int(r["lag"])
        v = proxies.pop(key)
        for k in r.keys()-{"window","method","lag"}:
            same((key,k),r[k],v[k])
    demand(not totals and not proxies and not observed,"reconciliation")
    reconciliation(folder,yearly)
    output(dict(direction_pairs=n,price_times=len(q),monthly_draws=20000,errors=0),dest)


if __name__=="__main__":
    check(*map(Path,sys.argv[1:]))
