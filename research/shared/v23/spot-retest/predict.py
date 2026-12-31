"""LC04. Freeze the candidate stream and selections before calling score.py."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from data import M, DAY, CUT, EPOCH, bars, quotes, check, save

AUG = ["p", "d", "r", "f", "v", "dd", "dr", "df", "fv"]


def extrema(tape, i):
    def high_low(k, w, off, op):
        return op(sliding_window_view(tape[:, k], w)[i-off], axis=1)
    return (high_low(2, 60, 65, np.min), high_low(1, 60, 65, np.max),
            high_low(2, 5, 5, np.min), high_low(1, 5, 5, np.max))


def triggers(perp, spot, i):
    good = np.ones(len(i), dtype=bool)
    for tape in (perp, spot):
        count = np.r_[0, np.cumsum(tape[:, 4] <= 0)]
        good &= count[i] == count[i-66]
    lo, hi, low, high = extrema(perp, i)
    start, prev, close = (perp[i-k, 3] for k in (66, 6, 1))
    inside = good & (close > lo) & (close < hi)
    long = inside & (low < lo) & (high <= hi) & ((start-prev)*10000 >= 20*start)
    short = inside & (high > hi) & (low >= lo) & ((prev-start)*10000 >= 20*start)
    return long.astype(int)-short.astype(int), good


def spaced(i, directions):
    accepted = []
    until = -1
    for j in np.flatnonzero(directions):
        if i[j] >= until:
            accepted.append(j)
            until = i[j]+60
    return np.asarray(accepted, dtype=int)


def features(tape, i, s):
    lo, hi, low, high = extrema(tape, i)
    edge = np.where(s > 0, lo, hi)
    probe = np.where(s > 0, low, high)
    window = tape[i[:, None]-np.arange(5, 0, -1)]
    volume = window[:, :, 4].sum(axis=1)
    ref = sliding_window_view(tape[:, 4], 60)[i-65].sum(axis=1)
    start = tape[i-66, 3]
    p = -10000*s*(tape[i-6, 3]-start)/start
    d = 10000*s*(probe-edge)/edge
    r = 10000*s*(tape[i-1, 3]-edge)/edge
    f = s*(2*window[:, :, 5].sum(axis=1)/volume - 1)
    v = np.log(12*volume/ref)
    return p, d, r, f, v


def pool(perp, spot):
    times = np.arange(CUT[0], CUT[-1]-36*M+1, 5*M)
    i = (times-EPOCH)//M
    side, good = triggers(perp, spot, i)
    keep = spaced(i, side)
    s = side[keep]
    p, d, r, f, v = features(perp, i[keep], s)
    _, sd, sr, sf, sv = features(spot, i[keep], s)
    x = np.column_stack([p, d, r, f, v, sd-d, sr-r, sf-f, sf*sv]).round(6)
    check(np.isfinite(x).all(), "features")
    block = np.searchsorted(CUT, times, side="right")-1
    counts = pd.DataFrame(dict(block=block, grid=1, complete=good, raw=side != 0,
                               retained=np.isin(times, times[keep]))).groupby("block").sum()
    candidates = pd.DataFrame(x, columns=AUG)
    candidates.insert(0, "side", s)
    candidates.insert(0, "block", block[keep])
    candidates.insert(0, "t", times[keep])
    return candidates, counts.reset_index()


def targets(q, price, cut):
    times, s = q.t.to_numpy(), q.side.to_numpy()
    check((times < cut-7*DAY).all(), "embargo")
    idx = (times-CUT[0])//M
    y = []
    for delay in (2, 5):
        a, b = price[idx+delay], price[idx+delay+30]
        y.append(np.where((a > 0) & (b > 0), s*(b-a) > 0, np.nan))
    return np.mean(y, axis=0)


def model(X, y, Z):
    mu, scale = X.mean(axis=0), X.std(axis=0)
    scale[scale == 0] = 1
    z = (X-mu)/scale
    w = np.linalg.solve(z.T@z + 0.1*len(z)*np.eye(z.shape[1]), z.T@(y-y.mean()))
    coef = w/scale
    intercept = y.mean()-mu@coef
    return (X@coef+intercept).round(10), (Z@coef+intercept).round(10), [intercept, *coef]


def forecast(q, price):
    result, fits = [], []
    for b in range(4, 12):
        cutoff = CUT[b]
        for s in (1, -1):
            sub = q[q.side == s]
            train = sub[(sub.t >= CUT[b-4]) & (sub.t < cutoff-7*DAY)]
            test = sub[sub.block == b]
            y = targets(train, price, cutoff)
            ok = np.isfinite(y)
            train, y = train[ok], y[ok]
            check(len(y) >= 200, "few train rows")
            calls = test[["t", "block", "side"]].copy()
            for arm, cols in (("A", AUG), ("B", AUG[:5]), ("C", ["p"])):
                X, Z = train[cols].to_numpy(), test[cols].to_numpy()
                if arm == "C":
                    fitted, pred, weights = X[:, 0], Z[:, 0], [0., 1.]
                else:
                    fitted, pred, weights = model(X, y, Z)
                threshold = np.sort(fitted)[-144]
                calls[arm.lower()] = pred
                calls[arm] = (pred >= threshold).astype(int)
                fits.append(dict(block=b, side=s, model=arm, cut=cutoff,
                                 n=len(y), missing=(~ok).sum(), first=train.t.min(),
                                 last=train.t.max(), threshold=threshold,
                                 train_selected=(fitted >= threshold).sum(),
                                 test=len(test), selected=calls[arm].sum(),
                                 **dict(zip(["constant", *cols], weights))))
            result.append(calls)
    calls = pd.concat(result).sort_values("t").reset_index(drop=True)
    check(calls.t.diff().dropna().ge(60*M).all() and calls.t.is_unique, "cooldown")
    check(np.array_equal(calls.t, q.t[q.block >= 4]), "missing anchor")
    return calls["t block side a b c A B C".split()], pd.DataFrame(fits)


def main(folder, arc, out):
    perp, spot = bars(folder, "perp"), bars(folder, "spot")
    q, counts = pool(perp, spot)
    calls, fits = forecast(q, quotes(arc, perp)[0])
    out.mkdir()
    for frame, name in ((counts, "grid"), (calls, "calls"), (fits, "fit")):
        save(frame, out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
