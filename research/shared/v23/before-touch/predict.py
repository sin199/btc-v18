"""Fit before calibration, then lock all out-of-time decisions including abstentions."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from data import CUT, M, EPOCH, DAY, bars, quotes, save, check
from events import FEATURES, observe, pool


def ridge(x, y, z):
    mu, sd = x.mean(axis=0), x.std(axis=0)
    sd[sd == 0] = 1
    scaled = (x-mu)/sd
    bias = y.mean(axis=0)
    coef = np.linalg.solve(scaled.T@scaled + 0.1*len(x)*np.eye(x.shape[1]),
                           scaled.T@(y-bias))
    scores = (((z-mu)/sd)@coef+bias).round(10)
    raw = coef/sd[:, None]
    return scores, np.vstack([bias-mu@raw, raw])


def labels(train, tape, market, boundary):
    check((train.t < boundary-7*DAY).all(), "embargo")
    check((train.t+36*M <= boundary).all(), "training outcomes not mature")
    prices = [observe(train, d, tape, market) for d in (2, 5)]
    valid = np.logical_and.reduce([(p.entry > 0) & (p.exit > 0) for p in prices])
    y = np.column_stack([
        np.mean([p[field].to_numpy() == side for p in prices], axis=0)
        for field in ("usable_side", "actual") for side in (1, -1)])
    return valid, y


def decisions(scores, edge):
    return np.where(scores[:, 0] > scores[:, 1], 1,
                    np.where(scores[:, 0] < scores[:, 1], -1, -edge))


def forecast(q, tape, market):
    fits, calls, cuts = [], [], []
    names = ["ap", "am", "bp", "bm"]
    for b in range(4, 12):
        train = q[(q.t >= CUT[b-4]) & (q.t < CUT[b-1]-7*DAY)]
        valid, y = labels(train, tape, market, CUT[b-1])
        work = q[((q.t >= CUT[b-1]) & (q.t < CUT[b]-7*DAY)) | (q.block == b)].copy()
        cal = work.t < CUT[b]
        check(cal.sum() >= 72 and (work.loc[cal, "t"] < CUT[b]-7*DAY).all(), "calibration")
        work[names] = np.nan
        for e in (1, -1):
            use = (train.e.to_numpy() == e) & valid
            check(use.sum() >= 150, "small fit")
            train_e = train.loc[use]
            target = work.e == e
            pred, weights = ridge(train_e[list(FEATURES)].to_numpy(), y[use],
                                  work.loc[target, list(FEATURES)].to_numpy())
            work.loc[target, names] = pred
            for k, name in enumerate(names):
                fits.append(dict(block=b, e=e, output=name, n=len(train_e),
                                 missing=((train.e == e) & ~valid).sum(),
                                 first=train_e.t.min(), last=train_e.t.max(),
                                 label_mean=y[use, k].mean(),
                                 **dict(zip(["intercept", *FEATURES], weights[:, k]))))
        check(np.isfinite(work[names].to_numpy()).all(), "score")
        for arm in ("A", "B"):
            col = arm.lower()
            pred = work[[col+"p", col+"m"]].to_numpy()
            score = pred.max(axis=1)
            threshold = np.sort(score[cal])[-72]
            work[arm] = (score >= threshold).astype(int)
            work[col] = decisions(pred, work.e.to_numpy())
            cuts.append(dict(block=b, arm=arm, cutoff=CUT[b], calibration=cal.sum(),
                             first=work.t[cal].min(), last=work.t[cal].max(),
                             threshold=threshold, kept=work[arm][cal].sum(),
                             test=(~cal).sum(), chosen=work[arm][~cal].sum()))
        calls.append(work.loc[~cal, "t block H L e A B a b ap am bp bm".split()])
    table = pd.concat(calls, ignore_index=True)
    check(np.array_equal(table.t, q.t[q.block >= 4]), "test coverage")
    return table, pd.DataFrame(fits), pd.DataFrame(cuts)


def main(folder, arc, out):
    p, s = bars(folder, "perp"), bars(folder, "spot")
    q, grid = pool(p, s)
    check(q.t.diff().dropna().ge(60*M).all(), "cooldown")
    calls, fits, cuts = forecast(q, p[(CUT[0]-EPOCH)//M-1:], quotes(arc, p))
    out.mkdir()
    for name, frame in (("calls", calls), ("grid", grid), ("fit", fits), ("thresholds", cuts)):
        save(frame, out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
