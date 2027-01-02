"""Compare the public extension table with pooled and intersection predictions."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, M, EPOCH, bars, check, save
from transfer import HOUR, PERIODS, FILES, verify, read, HERE


def auc(y, p):
    pos = np.asarray(y, dtype=bool)
    a, b = pos.sum(), len(pos)-pos.sum()
    if not a or not b:
        return np.nan
    rank = pd.Series(np.asarray(p)).rank(method="average").to_numpy()
    return (rank[pos].sum()-a*(a+1)/2)/(a*b)


def metrics(g):
    y = g.y.to_numpy()
    p = g.p.astype(np.float64).clip(1e-12, 1-1e-12).to_numpy()
    by = [auc(v.y, v.p) for _, v in g.groupby("fold")]
    check(len(by) == 16 and np.isfinite(by).all(), "missing fold")
    return dict(n=len(g), auc=auc(y, p), mean_auc=np.mean(by), above=sum(a > .5 for a in by),
                accuracy=np.mean((p > .5) == y), up=y.mean(),
                logloss=-np.mean(y*np.log(p)+(1-y)*np.log1p(-p)))


def compare(ref, period, model, row):
    horizon = str(PERIODS[period])+"h"
    subset = (ref.experiment.eq("Training window 2023-26") if period == "expand" else
              ref.experiment.eq("Horizon") & ref.period.eq("oos") & ref.variant.eq(horizon))
    name = "Extra trees" if model == "ET" else "Logit L2 (ridge)"
    r = ref.loc[subset & (ref.model == name)]
    check(len(r) == 1, "reference")
    target = r.iloc[0]
    check(row["n"] == target.n and str(row["above"])+"/16" == target.new_win, "n or wins")
    check(abs(row["auc"]-target.new_auc) < 1e-10 and
          abs(row["mean_auc"]-target.new_blk) < 1e-10, "published AUC")


def main(folder, paper, out):
    verify(HERE, "LOCK.sha256")
    verify(paper, "PAPER.sha256")
    spot = bars(folder, "spot")
    ref = pd.read_csv(paper/"extension_summary.csv")
    parts = {(h, m): read(paper, h, m, labels=True) for h in PERIODS for m in FILES}
    times = set.intersection(*(set(g.index) for g in parts.values()))
    result, labels = [], []
    for (h, m), g in parts.items():
        check(np.array_equal(g.y, (g.fwd_ret > 0).astype(int)), "return label")
        width = PERIODS[h]
        v = g[(g.index >= CUT[4]) & (g.index+HOUR*width <= CUT[-1])]
        i = (v.index.to_numpy()-EPOCH)//M-1
        calc = spot[i+60*width, 3]/spot[i, 3]-1
        labels.append(dict(period=h, model=m, n=len(i), bad_sign=((calc > 0) != v.y).sum(),
                           max_error=np.max(np.abs(v.fwd_ret.to_numpy()-calc))))
        for sample, x in (("all", g), ("common", g[g.index.isin(times)])):
            row = metrics(x)
            if sample == "all":
                compare(ref, h, m, row)
            result.append(dict(sample=sample, period=h, model=m, **row))
    save(pd.DataFrame(result), out, "paper")
    save(pd.DataFrame(labels), out, "spot_check")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
