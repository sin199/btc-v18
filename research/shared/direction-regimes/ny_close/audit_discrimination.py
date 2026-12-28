"""Independent verification using weighted score groups, not pairs of months."""
import json
import math
from pathlib import Path
import sys
import numpy as np
from paired_impact.independent import read,same,month
from .audit_comparison import quantile
from .design import ROOT,verify,dump,check


def ranked(y,score,bin_id,months):
    order = np.unique(score,return_inverse=True)[1]
    def calculate(w):
        w = w[:,bin_id]
        h = int(order.max()+1)
        x = (np.arange(len(w))[:,None]*h+order).ravel()
        p = np.bincount(x,weights=(w*y).ravel(),minlength=len(w)*h).reshape(len(w),h)
        n = np.bincount(x,weights=(w*(~y)).ravel(),minlength=len(w)*h).reshape(len(w),h)
        denom = p.sum(1)*n.sum(1)
        top = (p*(np.cumsum(n,axis=1)-n/2)).sum(1)
        return top[denom>0]/denom[denom>0]
    base = calculate(np.ones((1,months),dtype=int))[0]
    samples = np.random.default_rng(21450).integers(0,months,size=months*20000).reshape(-1,months)
    values = []
    for section in np.array_split(samples,100):
        weights = np.vstack([np.bincount(a,minlength=months) for a in section])
        values.append(calculate(weights))
    full = np.concatenate(values)
    return float(base),quantile(full,.025),quantile(full,.975),int(20000-len(full))


def audit(market,directory,dest):
    verify("LOCK","DISCRIMINATION_CODE")
    raw = {}
    for q in read(market/"quotes.csv.gz"):
        t,k = int(q["t"]),int(q["lag"])
        if k in [180,360]:
            ok = int(q["entry"]) and int(q["pre_sec"])==-1 and 300<=int(q["hit_sec"])<1800
            raw[t,k] = int(q["first_side"]) if ok else 0
    obs = {int(r["t"]):r for r in read(ROOT/"locked/visible.csv.gz")}
    model = {(r["clock"],r["start"]):r for r in json.loads((ROOT/"locked/weights.json").read_text())}
    counts = {(r["clock"],int(r["start"])):r for r in read(ROOT/"locked/training.csv")}
    ref = {int(r["t"]):r for r in read(ROOT/"locked/calls.csv")}
    items = {(int(r["t"]),r["method"]):r for r in read(directory/"scores.csv.gz")}
    evidence = {}
    for t,item in ref.items():
        w,c,start = item["window"],item["clock"],int(item["block"])
        y = raw[t,180] if raw[t,180]==raw[t,360] else 0
        for m,width in [("P",4),("W",9)]:
            row = items.pop((t,m))
            check(row["clock"]==c and row["window"]==w and int(row["target"])==y,"resolution")
            coef = model[c,start][m]
            cols = "r50 r10 range50 location basis48 perp50 perp10 spot48 spot8".split()[:width]
            z = [1.]+[max(-4.,min(4.,(float(obs[t][k])-mu)/sd))
                      for k,mu,sd in zip(cols,coef["mean"],coef["sd"],strict=True)]
            def prob(key):
                s = math.fsum(x*b for x,b in zip(z,coef[key],strict=True))
                return 1/(1+math.exp(-s))
            u,d = prob("up"),prob("down")
            count = counts[c,start]
            pos = int(count["up"])+int(count["down"])
            check(int(row["above_one"])==int(u+d>1),"two independent heads")
            for q,value,prior in [("activity",u+d,pos/int(count["n"])),
                                  ("direction",u/(u+d),int(count["up"])/pos)]:
                score = round(1e8*value)
                same(q,row[q],score)
                same(q,row[q+"_prior"],prior)
                if q=="activity" or y:
                    event = y!=0 if q=="activity" else y>0
                    evidence.setdefault((w,c,m,q),[]).append((t,event,score,prior,u+d>1))
    check(not items,"excess data")
    for row in read(directory/"auc.csv"):
        key = tuple(row[k] for k in ("window","clock","method","question"))
        records = evidence.pop(key)
        dates,y,s,p,large = map(np.asarray,zip(*records))
        first = "2023-12" if key[0]=="primary" else "2026-06"
        base = int(first[:4])*12+int(first[5:])
        def number(t):
            value = month(int(t))
            return int(value[:4])*12+int(value[5:])-base
        k = np.array([number(t) for t in dates])
        auc,low,high,absent = ranked(y,s,k,30 if key[0]=="primary" else 6)
        brier = sum((min(1,sc/1e8)-int(e))**2 for sc,e in zip(s,y))/len(y)
        constant = sum((v-int(e))**2 for v,e in zip(p,y))/len(y)
        data = dict(n=len(y),positive=int(y.sum()),auc=auc,low=low,high=high,
                    unusable_draws=absent,brier=float(brier),training_constant=float(constant),
                    difference=float(brier-constant),sum_above_one=int(large.sum()))
        for name,value in data.items():
            same(name,row[name],value)
    check(not evidence,"omitted group")
    dump(dict(checked_scores=2*len(ref),intervals=16,draws=20000,differences=0),dest)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
