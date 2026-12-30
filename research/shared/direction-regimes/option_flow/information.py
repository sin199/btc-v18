"""Secondary explanation of locked probabilities. No score threshold or signal selection."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from .common import HERE, ensure, verify, write_rows


def auc(y, p):
    rank = rankdata(p, method="average")
    positives = int(y.sum())
    negatives = y.size-positives
    return float((rank[y].sum()-positives*(positives+1)/2)/(positives*negatives)) if positives*negatives else ""


def table(lock, panel):
    keys = ["window", "clock", "month", "d"]
    sides = panel[panel.minutes.isin([2, 5])].pivot(index=keys, columns="minutes", values="side")
    p = lock.merge(sides.reset_index(), on=keys, how="inner", validate="1:1")
    ensure(len(p) == len(lock) == len(sides) == 921, "probability inputs")
    results, monthly = [], []
    for (window, clock), g in p.groupby(["window", "clock"]):
        for name, side in (("up", 1), ("down", -1)):
            labels = ((g[2] == side) & (g[5] == side)).to_numpy()
            parts = dict(window=window, clock=clock, head=name)
            stats = dict(n=len(labels), positives=int(labels.sum()), realized=float(labels.mean()))
            scores = {}
            for method in ("Control", "Flow"):
                pred = g[name+"_"+method].to_numpy()/1e8
                ensure(((pred >= 0) & (pred <= 1)).all(), "probability range")
                scores[method] = (pred-labels)**2
                stats[method+"_mean"] = float(np.mean(pred))
                stats[method+"_auc"] = auc(labels, pred)
                stats[method+"_brier"] = float(scores[method].mean())
            change = scores["Flow"]-scores["Control"]
            blocks = []
            for m in sorted(set(g.month)):
                mask = g.month.to_numpy() == m
                loss = change[mask].mean()
                blocks.append(loss)
                monthly.append(dict(**parts, month=m, n=int(mask.sum()), positives=int(labels[mask].sum()),
                                    control=float(scores["Control"][mask].mean()), flow=float(scores["Flow"][mask].mean()),
                                    delta=float(loss)))
            results.append(dict(**parts, **stats, delta=float(change.mean()), months=len(blocks),
                                improved=sum(int(f < 0) for f in blocks)))
    return results, monthly


def run(result, out):
    verify("READER", "LOCK", "SCORING", "RESULT")
    preds = pd.read_csv(HERE/"lock/predictions.csv")
    market = pd.read_csv(result/"paths.csv.gz")
    totals, observations = table(preds, market)
    out.mkdir()
    write_rows(out/"heads.csv", totals)
    write_rows(out/"month.csv", observations)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
