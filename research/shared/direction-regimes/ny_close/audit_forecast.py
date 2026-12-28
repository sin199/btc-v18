"""Re-derive every clock and decision with independent indexing, targets and optimizer.

Do not import forecast.py, the calendar library, the training label helper or the
production numerical solver. This audit never reads evaluation return tables.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import math
import sys
import numpy as np
import pandas as pd
from scipy.optimize import least_squares

from .design import ROOT, verify, dump, check, inputs

MINUTE = 60_000
DAY = 86_400_000
EPOCH = 1638316800000
COL = "r50 r10 range50 location basis48 perp50 perp10 spot48 spot8".split()
FOLDS = [1701388800000,1717200000000,1733011200000,1748736000000,1764547200000,1780272000000]


def weekdays():
    base = datetime(2021,12,1,tzinfo=timezone.utc)
    def sunday(y,m,k):
        t = datetime(y,m,1,tzinfo=timezone.utc)
        return t + timedelta(days=6-t.weekday()+7*(k-1))
    result = []
    while base.year<2026 or (base.year==2026 and base.month<12):
        if base.isoweekday()<=5:
            summertime = sunday(base.year,3,2)<=base<sunday(base.year,11,1)
            difference = 4 if summertime else 5
            for h in [14,15]:
                t = int(base.timestamp())*1000 + (60*(h+difference)+49)*MINUTE
                part = "train" if t<FOLDS[0] else ("recent" if t>=FOLDS[-1] else "primary")
                result.append((base.date().isoformat(),str(h)+":50",-difference,t,
                               (t-EPOCH)//MINUTE,part))
        base += timedelta(days=1)
    return pd.DataFrame(result,columns=["day","clock","offset","t","i","window"])


def row(p,s,until):
    # Physical prefix truncation, exclusive end. No subsequent bars available here.
    p,s = p[:until],s[:until-2]
    a,b = p[-50:],s[-48:]
    if 0 in a[:,4] or 0 in b[:,4]:
        return [np.nan]*11
    def move(k):
        return 1e4*(int(k[-1,3])/int(k[0,0])-1)
    def imbalance(k):
        v = sum(map(int,k[:,4]))
        buy = sum(map(int,k[:,5]))
        return (buy-(v-buy))/v
    c = int(a[-1,3])
    hi = int(max(a[:,1]))
    lo = int(min(a[:,2]))
    return [move(a),move(a[40:]),1e4*(hi-lo)/int(a[0,0]),
            .5 if hi==lo else (c-lo)/(hi-lo),move(a[:-2])-move(b),
            imbalance(a),imbalance(a[-10:]),imbalance(b),imbalance(b[40:]),
            np.sign(c-int(a[35,0])),np.sign(c-int(a[0,0]))]


def first(p,k,delay):
    def hit(j,anchor):
        radius = (int(anchor)+499)//500
        up = p[j,1]>=anchor+radius
        down = p[j,2]<=anchor-radius
        if up or down:
            return int(up)-int(down)
        return None
    if any(hit(j,p[k-1,3]) is not None for j in range(k,k+delay)):
        return 0
    start = k+delay
    for delta in range(30):
        d = hit(start+delta,p[start,0])
        if d is not None:
            return int(d) if delta>=5 else 0
    return 0


def fit(X,Y):
    mu = np.average(X,axis=0)
    centered = X-mu
    sd = np.sqrt(np.average(centered**2,axis=0))
    sd[sd==0] = 1
    def fixed(u):
        return np.c_[np.ones(len(u)),np.maximum(-4.,np.minimum(4.,(u-mu)/sd))]
    a = fixed(X)
    def prob(z):
        return 1/(1+np.exp(-z))
    def head(sign):
        y = (Y==sign).astype(float)
        def score(w):
            g = (prob(a@w)-y)@a
            g[1:] += 50*w[1:]
            return g
        r = least_squares(score,np.zeros(a.shape[1]),method="lm",jac="3-point",
                          ftol=1e-13,xtol=1e-13,gtol=1e-13)
        check(r.success and max(abs(r.fun))<1e-8, "independent fit")
        return r.x
    up,dn = head(1),head(-1)
    def predict(u):
        z = fixed(u)
        return np.where(np.isfinite(u).all(axis=1),np.rint(1e8*(prob(z@up)-prob(z@dn))),0)
    return (mu,sd,up,dn),predict


def run(folder,book,dest):
    verify("CODE","LOCK")
    p,s = inputs(folder)
    calendar = weekdays()
    data = pd.read_csv(book/"visible.csv.gz")
    pd.testing.assert_frame_equal(calendar,data[calendar.columns],check_exact=True)
    values = np.array([row(p,s,int(i)+1) for i in calendar.i])
    np.testing.assert_allclose(values,data[COL+["s15","s50"]],rtol=1e-12,atol=1e-10,equal_nan=True)
    active = calendar[calendar.window!="train"].copy().reset_index(drop=True)
    calls = pd.read_csv(book/"calls.csv")
    later = pd.read_csv(book/"refresh.csv.gz")
    for f in [calls,later]:
        for k in ["t","clock","day"]:
            check(f[k].equals(active[k]), k)
        check((f.block==np.array(FOLDS)[np.searchsorted(FOLDS,f.t,side="right")-1]).all(),"fold")
    check(calls.window.equals(active.window) and calls.offset.equals(active.offset),"partition")
    before = values[calendar.window!="train"]
    after = np.array([row(p,s,int(i)+6) for i in active.i])
    np.testing.assert_allclose(after[:,:9],later[COL],rtol=1e-12,atol=1e-10,equal_nan=True)
    check((later.asof_ms==calls.t+361000).all(),"separate as-of time")
    good = np.isfinite(before).all(axis=1).astype(int)
    check((calls.available==good).all() and
          (later.available==np.isfinite(after).all(axis=1)).all(),"eligibility")
    f15,f50 = np.nan_to_num(before[:,-2:]).astype(int).T
    for col,d in zip(("trend15","fade15","fade50","long","short"),(f15,-f15,-f50,good,-good),strict=True):
        check(np.array_equal(calls[col],d),col)
    logs = pd.read_csv(book/"training.csv").set_index(["clock","start"])
    spec = {(x["clock"],x["start"]):x for x in json.loads((book/"weights.json").read_text())}
    check(len(logs)==len(spec)==12,"fold count")
    counts = []
    for h in ("14:50","15:50"):
        for block in FOLDS:
            limit = (block-DAY-EPOCH)//MINUTE
            prefix = p[:limit]
            indices = []
            labels = []
            for n in calendar.index[(calendar.clock==h)&(calendar.i+37<=limit)]:
                i = int(calendar.i[n])
                if np.isfinite(values[n]).all() and np.all(prefix[i:i+37,4]>0):
                    indices.append(n)
                    labels.append([int(calendar.t[n]),first(prefix,i,3),first(prefix,i,6)])
            z = np.array(labels,dtype="<i8")
            y = np.where(z[:,1]==z[:,2],z[:,1],0)
            ref = logs.loc[h,block]
            last = int(z[-1,0])+37*MINUTE
            check(ref.cutoff==block-DAY and ref.last_end==last and block-last>=DAY,"purge")
            check(ref.n==len(y) and ref.up==sum(y==1) and ref.down==sum(y==-1)
                  and ref.neither==sum(y==0),"label counts")
            check(sha256(z.tobytes()).hexdigest()==ref.labels_sha256,"training path")
            use = (calls.clock==h)&(calls.block==block)
            for tag,width in [("W",9),("P",4)]:
                result,scorer = fit(values[indices,:width],y)
                frozen = spec[(h,block)][tag]
                for key,arr in zip(["mean","sd","up","down"],result,strict=True):
                    np.testing.assert_allclose(frozen[key],arr,rtol=1e-8,atol=1e-9)
                checks = [(calls,before,tag)]+([(later,after,"R")] if tag=="W" else [])
                for table,x,code in checks:
                    scores = scorer(x[use,:width])
                    stored = table.loc[use,code+"_score"].to_numpy()
                    check(np.array_equal(np.sign(scores),table.loc[use,code]),"side "+code)
                    check(np.array_equal(np.sign(stored),table.loc[use,code]),"stored "+code)
                    delta = abs(stored-scores)
                    check(delta.max()<=1,"rounded score "+code)
                    counts.append(dict(clock=h,block=block,model=code,checked=int(use.sum()),
                                       purge_minutes=(block-last)//MINUTE,one_unit=int(sum(delta!=0))))
    result = dict(calendar=len(data),predictions=len(calls),prefixes=len(data)+len(later),
                  score_checks=sum(r["checked"] for r in counts),independent_heads=48,
                  minimum_purge=min(r["purge_minutes"] for r in counts),
                  quantization_differences=sum(r["one_unit"] for r in counts),
                  changed_signs=0,folds=counts)
    dump(result,dest)
    print({k:v for k,v in result.items() if k!="folds"})


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
