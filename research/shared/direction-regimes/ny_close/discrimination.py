"""Diagnostic only, no re-ranking or filtering. Same ideas as RG20E with per-second truth.

The two delayed observations must both offer a clean five-minute lead on the
same side to count as an opportunity. Order the full calendar by u+d, then
order only these opportunities by u/(u+d). The latter question cannot be
answered by selecting the subset in real time. Scores are rounded at 1e-8.
"""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.special import expit
from onset_clock.predict import design

from .comparison import weight
from .design import ROOT, HEAD, FULL, verify, save, check


def ranking(labels,score,bins,draws):
    size = draws.shape[1]
    high,low = score[labels],score[~labels]
    ids = np.eye(size)[bins]
    left,right = ids[labels],ids[~labels]
    count = len(high)*len(low)
    check(count>0,"need both outcomes")
    gap = high[:,None]-low[None,:]
    pairs = left.T @ ((gap>0)+.5*(gap==0)) @ right
    # Each resampled positive month is paired with each sampled negative month.
    w = draws.astype(float)
    total = (w@left.sum(0))*(w@right.sum(0))
    valid = total>0
    boot = ((w@pairs)*w).sum(1)[valid]/total[valid]
    lo,hi = np.quantile(boot,[.025,.975])
    return pairs.sum()/count,lo,hi,int((~valid).sum())


def labels(quotes):
    q = pd.read_csv(quotes)
    data = []
    for k in [180,360]:
        current = q[q.lag==k].sort_values("t")
        clean = (current.entry>0)&(current.pre_sec<0)&current.hit_sec.between(300,1799)
        data.append(current.set_index("t").first_side.where(clean.to_numpy(),0))
    check(data[0].index.equals(data[1].index),"same opportunities")
    return data[0].where(data[0]==data[1],0)


def rows(folder):
    y = labels(folder/"quotes.csv.gz")
    data = pd.read_csv(ROOT/"locked/visible.csv.gz")
    dates = pd.read_csv(ROOT/"locked/calls.csv")
    training = pd.read_csv(ROOT/"locked/training.csv").set_index(["clock","start"])
    samples = dates.merge(data[["t",*FULL]],on="t",validate="1:1")
    check(samples.t.tolist()==y.index.tolist() and samples.available.eq(1).all(),"forecast scope")
    samples["target"] = y.to_numpy()
    out = []
    for row in json.loads((ROOT/"locked/weights.json").read_text()):
        k,clock = row["start"],row["clock"]
        g = samples[(samples.clock==clock)&(samples.block==k)]
        prior = training.loc[clock,k]
        for method,cols in (("W",FULL),("P",HEAD)):
            model = row[method]
            x = design(g[cols].to_numpy(),np.asarray(model["mean"]),np.asarray(model["sd"]))
            u,d = [expit(x@model[head]) for head in ("up","down")]
            check(np.array_equal(np.rint((u-d)*1e8),g[method+"_score"]),"same direction")
            table = g[["window","clock","t","target"]].copy()
            table["method"] = method
            table["activity"] = np.rint((u+d)*1e8).astype(np.int64)
            table["direction"] = np.rint(u/(u+d)*1e8).astype(np.int64)
            table["above_one"] = (u+d>1).astype(int)
            table["activity_prior"] = (prior.up+prior.down)/prior.n
            table["direction_prior"] = prior.up/(prior.up+prior.down)
            out.append(table)
    return pd.concat(out,ignore_index=True).sort_values(["t","method"],ignore_index=True)


def run(market,dest):
    verify("CODE","LOCK","SCORE_CODE","PRICE_CHECK","DISCRIMINATION_CODE")
    data = rows(market)
    report = []
    for (w,clock,method),g in data.groupby(["window","clock","method"]):
        k = 30 if w=="primary" else 6
        months = pd.to_datetime(g.t,unit="ms",utc=True).dt.strftime("%Y-%m")
        indices = pd.factorize(months,sort=True)[0]
        check(len(set(indices))==k,"paired months")
        weights = weight(k)
        for key in ["activity","direction"]:
            use = np.ones(len(g),bool) if key=="activity" else (g.target.to_numpy()!=0)
            score = g.loc[use,key].to_numpy()
            y = g.loc[use,"target"].to_numpy()
            event = y!=0 if key=="activity" else y>0
            auc,lo,hi,missing = ranking(event,score,indices[use],weights)
            brier = ((np.minimum(1,score/1e8)-event)**2).mean()
            null = ((g.loc[use,key+"_prior"].to_numpy()-event)**2).mean()
            report.append(dict(window=w,clock=clock,method=method,question=key,n=len(y),
                          positive=int(event.sum()),auc=auc,low=lo,high=hi,unusable_draws=missing,
                          brier=brier,training_constant=null,difference=brier-null,
                          sum_above_one=int(g.loc[use,"above_one"].sum())))
    dest.mkdir(exist_ok=False)
    save(data,dest/"scores.csv.gz")
    frame = pd.DataFrame(report)
    save(frame,dest/"auc.csv")
    print(frame[(frame.clock=="15:50")&(frame.method=="W")].to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
