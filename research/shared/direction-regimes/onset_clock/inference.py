"""Seven preregistered contrasts. Sample whole UTC months jointly; reselect the simple maximum."""
import numpy as np
import pandas as pd
from .source import check
from .measurement import calendar, ARMS, SIMPLE, PRIMARY

SEED = 28122619
N = 20_000
OTHER = ["C","V","H","U","best_simple"]


def by_month(first,paired):
    frames = []
    for w in ["primary","recent"]:
        months = calendar(w)
        ix = pd.MultiIndex.from_product([ARMS,months],names=["method","month"])
        pairs = paired[(paired.window==w)&(paired.used==1)]
        f = first[(first.window==w)&(first.used==1)]
        rows = pairs.assign(n=1,longs=pairs.direction.eq(1),shorts=pairs.direction.eq(-1),
                            long_ok_180=pairs.direction.eq(1)&pairs.right_180,
                            long_ok_360=pairs.direction.eq(1)&pairs.right_360,
                            short_ok_180=pairs.direction.eq(-1)&pairs.right_180,
                            short_ok_360=pairs.direction.eq(-1)&pairs.right_360)
        cols = ("n longs shorts long_ok_180 long_ok_360 short_ok_180 short_ok_360 right_180 right_360 "
                "early_180 early_360 both_right both_early gained lost conflict flat_or_missing "
                "same_return_sign max_right_sum flag").split()
        monthly = rows.groupby(["method","month"])[cols].sum().reindex(ix,fill_value=0)
        for lag in PRIMARY:
            g = f[f.lag==lag]
            agg = g.groupby(["method","month"])[["priced","positive","funded","net_bp","stress_bp"]].sum()
            monthly = monthly.join(agg.add_suffix("_"+str(lag)).reindex(ix,fill_value=0))
        monthly["window"] = w
        check(monthly.n.sum()==len(pairs),"out-of-calendar time")
        frames.append(monthly.reset_index())
    return pd.concat(frames,ignore_index=True)


def frequency(monthly):
    rows = []
    for (w,m),g in monthly.groupby(["window","method"]):
        rows.append(dict(window=w,method=m,months=len(g),signals=g.n.sum(),per_month=g.n.mean(),
                         min_month=g.n.min(),median_month=g.n.median(),max_month=g.n.max(),
                         zero=g.n.eq(0).sum(),at_least_20=g.n.ge(20).sum(),
                         long_months=g.longs.gt(0).sum(),short_months=g.shorts.gt(0).sum(),
                         both_70=((g.n>0)&(g.right_180*10>=7*g.n)&(g.right_360*10>=7*g.n)).sum()))
    return pd.DataFrame(rows)


def ratios(counts,weights):
    def ratio(name,metric):
        v = counts[name]
        total = weights@v.n.to_numpy(dtype=float)
        num = weights@v[metric].to_numpy(dtype=float)
        return np.divide(num,total,out=np.full(len(num),np.nan),where=total>0)
    out = {}
    for field in ("right_180","right_360","both_early"):
        vals = {m:ratio(m,field) for m in ARMS}
        vals["best_simple"] = np.max([vals[m] for m in SIMPLE],axis=0)
        for other in (["C","V"] if field=="both_early" else OTHER):
            out[field,other] = vals["K"]-vals[other]
    return out


def compare(monthly):
    primary = monthly[monthly.window=="primary"]
    months = calendar("primary")
    counts = {m:g.set_index("month").loc[months] for m,g in primary.groupby("method")}
    check(len(months)==30 and set(counts)==set(ARMS),"month pairing")
    rng = np.random.Generator(np.random.PCG64(SEED))
    draws = rng.integers(0,30,size=(N,30))
    w = np.zeros((N,30),dtype=np.float64)
    np.add.at(w,(np.arange(N)[:,None],draws),1)
    actual = ratios(counts,np.ones((1,30)))
    repeated = ratios(counts,w)
    q = .05/14
    records = []
    for field,other in actual:
        if field=="right_360":
            continue
        delta = repeated[field,other]
        ok = delta[np.isfinite(delta)]
        a,b = np.quantile(ok,[q,1-q],method="linear") if len(ok) else (np.nan,np.nan)
        records.append(dict(metric=field,other=other,delta=actual[field,other][0],
                            low=a,high=b,draws=N,undefined=N-len(ok),
                            positive=(len(ok)==N and a>0),
                            delta_360=actual["right_360",other][0] if field=="right_180" else np.nan))
    result = pd.DataFrame(records)
    check(len(result)==7,"multiplicity")
    k = counts["K"].sum()
    thresholds = {key:int(k[key]) for key in ["n","longs","shorts"]}
    sample = k.n>=600 and min(k.longs,k.shorts)>=100
    signals = {}
    for lag in ["180","360"]:
        for group,prefix in [("n","right_"),("longs","long_ok_"),("shorts","short_ok_")]:
            signals[group+"_"+lag] = bool(k[group]>0 and k[prefix+lag]*10>=k[group]*7)
    slow = result.loc[result.metric=="right_180","delta_360"]
    gates = dict(sample=bool(sample),accuracy=all(signals.values()),intervals=bool(result.positive.all()),
                 slower=bool(slow.gt(0).all()))
    best = {}
    for lag in PRIMARY:
        score = {label:float(counts[label]["right_"+str(lag)].sum()/counts[label].n.sum())
                 for label in SIMPLE}
        best[str(lag)] = [name for name,v in score.items() if v==max(score.values())]
    decision = dict(sample=thresholds,accuracy=signals,passed=bool(all(gates.values())),gates=gates,
                    best_simple=best,seed=SEED,replications=N,quantile=q)
    return result,decision
