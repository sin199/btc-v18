"""Observe activity around 16:00 and the paired placebo without adding an entry."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from onset_clock.quotes import scheduled
from .design import ROOT, START, M, verify, check, inputs, save
from .market import reconstruct
from .comparison import weight, interval

METRICS = ("abs_bp","signed_bp","right","trades","btc")


def observe(source,tape,cache):
    p,_ = inputs(source)
    t,x,_ = reconstruct(cache,tape)
    calls = pd.read_csv(ROOT/"locked/calls.csv")
    check(calls.t.equals(pd.Series(t)),"vote times")
    df = calls[["window","clock","day","t","W"]].copy()
    df["month"] = df.day.str[:7]
    keys = ("start","top","stop")
    present = np.ones(len(df),bool)
    marks = []
    for name,lag in zip(keys,[360,660,960],strict=True):
        tm,q,_ = scheduled(x,t,lag,0)
        df[name],df[name+"_ms"] = q,tm
        marks.append(q)
        present &= q>0
    df["available"] = present.astype(int)
    df["paired"] = df.groupby("day").available.transform("sum").eq(2).astype(int)
    grid = (t-START)//M
    for label,offset,a,b in [("before",360,marks[0],marks[1]),("after",660,marks[1],marks[2])]:
        def col(name):
            return label+"_"+name
        ticks = x[:,offset:offset+300]
        v = ticks[:,:,5:7].sum((1,2))
        trades = ticks[:,:,7].sum(1)
        data = p[grid[:,None]+offset//60+np.arange(5)]
        df[col("btc")] = v/1000
        df[col("trades")] = trades
        df[col("trade_diff")] = trades-data[:,:,6].sum(1)
        df[col("quantity_diff")] = v-data[:,:,4].sum(1)
        ret = 10000*(b-a)/np.where(present,a,np.nan)
        df[col("abs_bp")] = np.abs(ret)
        df[col("signed_bp")] = ret*df.W
        df[col("right")] = np.where(present,df[col("signed_bp")]>0,np.nan)
    return df,p


def profile(df,p):
    rows = []
    for (w,c),g in df[df.paired==1].groupby(["window","clock"]):
        indices = ((g.t.to_numpy()-START)//M)+11
        for minute in range(-10,20):
            bars = p[indices+minute]
            valid = bars[:,4]>0
            spread = (bars[valid,1]-bars[valid,2])*1e4/bars[valid,0]
            rows.append(dict(window=w,clock=c,minute=minute,observations=len(g),traded=int(sum(valid)),
                             avg_range_bp=float(spread.mean()),avg_trades=bars[:,6].mean(),
                             avg_volume_btc=bars[:,4].mean()/1000))
    return pd.DataFrame(rows)


def contrasts(df):
    rows = []
    for window,unit in df[df.paired==1].groupby("window"):
        early,late = (unit[unit.clock==h].set_index("day") for h in ("14:50","15:50"))
        check(early.index.equals(late.index),"paired days")
        m = early.groupby("month").size()
        check(len(m)==(30 if window=="primary" else 6),"all months")
        w = weight(len(m))
        denominator = w@m.to_numpy()
        for metric in METRICS:
            a,b,c,d = (s[col+"_"+metric] for s in (early,late) for col in ("before","after"))
            values = pd.DataFrame(dict(pre15=a,post15=b,pre16=c,post16=d,
                                       delta15=b-a,delta16=d-c,difference=(d-c)-(b-a)))
            totals = values.groupby(early.month).sum().to_numpy()
            simulation = (w@totals)/denominator[:,None]
            for j,f in enumerate(values):
                stats = interval(values[f].mean(),simulation[:,j])
                rows.append(dict(window=window,n=len(early),metric=metric,comparison=f,**stats))
    return pd.DataFrame(rows)


def run(source,tape,cache,dest):
    verify("CODE","LOCK","CLOCK_DESIGN","CLOCK_CODE","PRICE_CHECK")
    data,p = observe(source,tape,cache)
    grid = profile(data,p)
    comparisons = contrasts(data)
    dest.mkdir(exist_ok=False)
    save(data,dest/"dates.csv.gz")
    save(grid,dest/"profile.csv")
    save(comparisons,dest/"effects.csv")
    print(comparisons[comparisons.comparison=="difference"].to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
