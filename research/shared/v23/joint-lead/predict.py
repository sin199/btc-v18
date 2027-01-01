"""LC09. Train only on past labels. Calibrate from closed features alone."""
import hashlib
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, EPOCH, DAY, M, bars, check, quotes, save
from events import FEATURES, observe, pool

SCORES = [h+s for h in "abpj" for s in "pm"]


def targets(fast, slow):
    check(np.array_equal(fast.t, slow.t), "unpaired training rows")
    valid = (fast.entry.gt(0) & fast.exit.gt(0) & slow.entry.gt(0) & slow.exit.gt(0))
    columns = {}
    for side, key in ((1, "p"), (-1, "m")):
        a, b = fast.usable_side.eq(side), slow.usable_side.eq(side)
        columns["a"+key] = (a.astype(float)+b.astype(float))/2
        columns["b"+key] = (fast.actual.eq(side).astype(float)+slow.actual.eq(side).astype(float))/2
        columns["p"+key] = a & b
        columns["j"+key] = a & b & fast["first"].ge(6) & slow["first"].ge(6)
    return valid.to_numpy(), pd.DataFrame(columns)[SCORES].astype(float).to_numpy()


def ridge(x, y, z):
    mu, sd = x.mean(axis=0), x.std(axis=0)
    sd[sd == 0] = 1
    x = (x-mu)/sd
    bias = y.mean(axis=0)
    coef = np.linalg.solve(x.T@x + .1*len(x)*np.eye(x.shape[1]), x.T@(y-bias))
    return (((z-mu)/sd)@coef+bias).round(10)


def choose(w, head):
    a, b = w[head+"p"], w[head+"m"]
    return np.where(a == b, -w.e, np.where(a > b, 1, -1))


def rank(w, arm):
    if arm == "M":
        return (w.jp-w.jm).abs().round(10)
    return w[[arm.lower()+s for s in "pm"]].max(axis=1)


def split(q, k):
    fit = q[(q.t >= CUT[k-4]) & (q.t < CUT[k-1]-7*DAY)]
    cal = q[(q.t >= CUT[k-1]) & (q.t < CUT[k]-7*DAY)]
    test = q[(q.t >= CUT[k]) & (q.t < CUT[k+1])]
    check(fit.t.max()+36*M <= CUT[k-1] and len(cal) >= 72, "bad split")
    return fit, cal, test


def block(q, k, tape, market):
    fit, cal, test = split(q, k)
    valid, y = targets(*(observe(fit, d, tape, market) for d in (2, 5)))
    w = pd.concat([cal, test], ignore_index=True)
    w[SCORES] = np.nan
    training = []
    for side in (1, -1):
        mask = fit.e.to_numpy() == side
        keep = mask & valid
        train = fit.loc[keep]
        check(len(train) >= 150, "training rows")
        pred = w.e == side
        x = train[list(FEATURES)].to_numpy()
        z = w.loc[pred, list(FEATURES)].to_numpy()
        w.loc[pred, SCORES] = ridge(x, y[keep], z)
        counts = {"sum_"+s: value for s, value in zip(SCORES, y[keep].sum(axis=0))}
        training.append(dict(block=k, e=side, n=len(train), missing=(mask & ~valid).sum(),
                             first=train.t.min(), last=train.t.max(), cal_start=CUT[k-1],
                             test_start=CUT[k], **counts))
    check(np.isfinite(w[SCORES]).all().all(), "nonfinite score")
    for h in "abpj":
        w[h] = choose(w, h)
    cuts = []
    for arm in "APJM":
        score = rank(w, arm)
        sample = score.iloc[:len(cal)]
        cutoff = np.sort(sample)[-72]
        cuts.append(dict(block=k, arm=arm, n=len(cal), first=cal.t.min(), last=cal.t.max(),
                         threshold=cutoff, sent=(sample >= cutoff).sum()))
        w[arm] = (score >= cutoff).astype(int)
    cols = "t block H L e a b p j".split()+SCORES+list("APJM")
    return w.loc[w.block == k, cols], training, cuts


def verify(calls):
    path = Path(__file__).resolve().parent/"source/lc05_calls.csv"
    check(hashlib.sha256(path.read_bytes()).hexdigest() ==
          "68c295a6bdd7e64565ecd46d2540afc15f4f0da2b3a1934516e3e1fd09059cad", "LC05")
    prior = pd.read_csv(path, float_precision="round_trip")
    cols = "t block H L e A a b ap am bp bm".split()
    pd.testing.assert_frame_equal(calls[cols], prior[cols], check_exact=True)
    check(len(calls) == 12135 and calls.A.sum() == 670, "baseline size")


def main(folder, arc, dest):
    perp = bars(folder, "perp")
    q, grid = pool(perp, bars(folder, "spot"))
    market = quotes(arc, perp)
    tape = perp[(CUT[0]-EPOCH)//M-1:]
    results, fits, cuts = [], [], []
    for k in range(4, 12):
        rows, fit, cut = block(q, k, tape, market)
        results.append(rows)
        fits.extend(fit)
        cuts.extend(cut)
    calls = pd.concat(results, ignore_index=True)
    verify(calls)
    dest.mkdir()
    for name, table in (("calls", calls), ("grid", grid), ("fit", fits), ("thresholds", cuts)):
        save(pd.DataFrame(table), dest, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
