"""LC10. Construct and score the interior clock without looking at exterior calls."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, EPOCH, DAY, M, bars, check, quotes, save
from events import FEATURES, observe, edges, cooldown, features

EXTRA = ("po5", "po30", "so5", "so30")
SCORES = [h+s for h in "jbxu" for s in "pm"]


def interior(valid, h, l, high5, low5, p):
    width = h-l
    gap = np.minimum(h-p, p-l)
    ok = (valid & (high5 < h) & (low5 > l) & (width*10000 >= 20*p)
          & (4*gap > width) & (gap*10000 >= 10*p) & (gap*10000 <= 50*p))
    return np.where(ok, np.where(h-p < p-l, 1, -1), 0)


def opposed(tape, index):
    """Signed volume during opposing price moves, normalized by all volume."""
    rows = tape[index[:, None]+np.arange(-30, 0)]
    v = rows[:, :, 4]
    signed = 2*rows[:, :, 5]-v
    move = rows[:, :, 3]-rows[:, :, 0]
    pressure = np.where(np.sign(move) == -np.sign(signed), signed, 0)
    return [pressure[:, -n:].sum(axis=1)/v[:, -n:].sum(axis=1) for n in (5, 30)]


def pool(perp, spot):
    t = np.arange(CUT[0], CUT[-1]-36*M+1, 5*M)
    i = (t-EPOCH)//M
    valid, outer, h, l, hi, lo = edges(perp, spot, i)
    e = interior(valid, h, l, hi, lo, perp[i-1, 3])
    check(not ((e != 0) & (outer != 0)).any(), "overlap with outer rule")
    k = cooldown(i, e)
    block = np.searchsorted(CUT, t, side="right")-1
    grid = pd.DataFrame(dict(block=block, grid=1, complete=valid, raw=e != 0,
                             kept=np.isin(i, i[k]))).groupby("block").sum()
    i, h, l, hi, lo = (a[k] for a in (i, h, l, hi, lo))
    p = perp[i-1, 3]
    x = np.column_stack([10000*np.minimum(h-p, p-l)/p, 10000*(h-l)/p,
                         10000*(hi-lo)/p, (2*p-hi-lo)/np.maximum(1, hi-lo),
                         *features(perp, i), *features(spot, i),
                         *opposed(perp, i), *opposed(spot, i)]).round(6)
    check(np.isfinite(x).all(), "features")
    q = pd.DataFrame(dict(t=t[k], block=block[k], H=h, L=l, e=e[k]))
    q[list(FEATURES+EXTRA)] = x
    return q, grid.reset_index()


def targets(fast, slow):
    check(np.array_equal(fast.t, slow.t), "unpaired training rows")
    valid = fast.entry.gt(0) & fast.exit.gt(0) & slow.entry.gt(0) & slow.exit.gt(0)
    buffer = fast["first"].ge(6) & slow["first"].ge(6)
    cols = {}
    for side, key in ((1, "p"), (-1, "m")):
        cols["j"+key] = buffer & fast.usable_side.eq(side) & slow.usable_side.eq(side)
        cols["b"+key] = (fast.actual.eq(side).astype(float)+slow.actual.eq(side).astype(float))/2
    return valid.to_numpy(), pd.DataFrame(cols)[SCORES[:4]].astype(float).to_numpy()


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
        for fs, labels in ((FEATURES, "jb"), (FEATURES+EXTRA, "ux")):
            x = train[list(fs)].to_numpy()
            z = w.loc[pred, list(fs)].to_numpy()
            names = [h+s for h in labels for s in "pm"]
            w.loc[pred, names] = ridge(x, y[keep], z)
        counts = {"sum_"+s: value for s, value in zip(SCORES[:4], y[keep].sum(axis=0))}
        training.append(dict(block=k, e=side, n=len(train), missing=(mask & ~valid).sum(),
                             first=train.t.min(), last=train.t.max(), cal_start=CUT[k-1],
                             test_start=CUT[k], **counts))
    check(np.isfinite(w[SCORES]).all().all(), "nonfinite score")
    for head in "jbxu":
        w[head] = choose(w, head)
    score = w[["jp", "jm"]].max(axis=1)
    sample = score.iloc[:len(cal)]
    cutoff = np.sort(sample)[-72]
    cuts = [dict(block=k, arm="I", n=len(cal), first=cal.t.min(), last=cal.t.max(),
                 threshold=cutoff, sent=(sample >= cutoff).sum())]
    w["I"] = (score >= cutoff).astype(int)
    cols = "t block H L e j b x u".split()+SCORES+["I"]
    return w.loc[w.block == k, cols], training, cuts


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
    check(calls.t.diff().dropna().ge(60*M).all(), 'overlapping candidates')
    dest.mkdir()
    for name, table in (("calls", calls), ("grid", grid), ("fit", fits), ("thresholds", cuts)):
        save(pd.DataFrame(table), dest, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
