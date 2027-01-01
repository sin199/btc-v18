"""LC08: refit the LC05 heads, then apply three prospective clock rules."""
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from data import CUT, M, EPOCH, DAY, bars, quotes, save, check
from events import FEATURES, observe, features, edges, cooldown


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


def universe(perp, spot):
    """All raw LC05 opportunities. K recovers the continuous old candidate clock."""
    times = np.arange(CUT[0], CUT[-1]-36*M+1, 5*M)
    i = (times-EPOCH)//M
    valid, e, h, l, top, bottom = edges(perp, spot, i)
    k = np.zeros(len(times), dtype=int)
    k[cooldown(i, e)] = 1
    block = np.searchsorted(CUT, times, side="right")-1
    grid = pd.DataFrame(dict(block=block, grid=1, complete=valid, raw=e != 0,
                             kept=k)).groupby("block").sum().reset_index()
    keep = e != 0
    q = pd.DataFrame(dict(t=times[keep], block=block[keep], H=h[keep], L=l[keep],
                          e=e[keep], K=k[keep]))
    i, h, l, top, bottom = (a[keep] for a in (i, h, l, top, bottom))
    p = perp[i-1, 3]
    x = np.column_stack([10000*np.minimum(h-p, p-l)/p, 10000*(h-l)/p,
                         10000*(top-bottom)/p, (2*p-top-bottom)/np.maximum(1, top-bottom),
                         *features(perp, i), *features(spot, i)]).round(6)
    check(np.isfinite(x).all(), "nonfinite feature")
    q[list(FEATURES)] = x
    return q, grid


def issue(t, passes):
    """Clock is changed only for a qualifying and actually emitted row."""
    check(len(t) == len(passes) and (np.diff(t) > 0).all(), "clock order")
    result = np.zeros(len(t), dtype=int)
    result[cooldown(t//M, passes)] = 1
    return result


def cutoff(t, scores, budget=72):
    # Earliest eligible time always gives a maximum-size set with fixed spacing.
    # Adding opportunities cannot reduce that maximum. Ties enter as one group.
    values = np.unique(scores)
    check(len(values) and budget > 0 and np.isfinite(scores).all(), "scores")
    low, high = -1, len(values)
    while high-low > 1:
        mid = (low+high)//2
        if issue(t, scores >= values[mid]).sum() >= budget:
            low = mid
        else:
            high = mid
    check(low >= 0, "calibration cannot support budget")
    return values[low]


def fit_one(q, tape, market, k):
    train = q[(q.K == 1) & (q.t >= CUT[k-4]) & (q.t < CUT[k-1]-7*DAY)]
    valid, y = labels(train, tape, market, CUT[k-1])
    w = q[((q.t >= CUT[k-1]) & (q.t < CUT[k]-7*DAY)) | (q.block == k)].copy()
    names = ["ap", "am", "bp", "bm"]
    w[names] = np.nan
    fits = []
    for e in (1, -1):
        use = (train.e.to_numpy() == e) & valid
        check(use.sum() >= 150, "training count")
        fit = train.loc[use]
        target = w.e == e
        pred, _ = ridge(fit[list(FEATURES)].to_numpy(), y[use],
                        w.loc[target, list(FEATURES)].to_numpy())
        w.loc[target, names] = pred
        fits.append(dict(block=k, e=e, n=len(fit), missing=((train.e == e) & ~valid).sum(),
                         first=fit.t.min(), last=fit.t.max(), cal_start=CUT[k-1],
                         test_start=CUT[k]))
    check(np.isfinite(w[names]).all().all(), "missing forecast")
    w["a"] = decisions(w[["ap", "am"]].to_numpy(), w.e.to_numpy())
    w["b"] = decisions(w[["bp", "bm"]].to_numpy(), w.e.to_numpy())
    w["strength"] = w[["ap", "am"]].max(axis=1)
    cal = w.loc[w.t < CUT[k]]
    check(cal.t.max() < CUT[k]-7*DAY and cal.K.sum() >= 72, "calibration boundary")
    old = np.sort(cal.strength[cal.K == 1])[-72]
    new = cutoff(cal.t.to_numpy(), cal.strength.to_numpy())
    test = w.loc[w.block == k].copy()
    test["old"] = (test.strength >= old).astype(int)
    test["new"] = (test.strength >= new).astype(int)
    thresholds = dict(block=k, first=cal.t.min(), last=cal.t.max(), candidates=len(cal),
                      k_rows=cal.K.sum(), old=old, new=new,
                      cal_A=((cal.K == 1) & (cal.strength >= old)).sum(),
                      cal_E=issue(cal.t.to_numpy(), (cal.strength >= old).to_numpy()).sum(),
                      cal_C=issue(cal.t.to_numpy(), (cal.strength >= new).to_numpy()).sum())
    return test["t block H L e K a b ap am bp bm old new".split()], fits, thresholds


def forecast(q, tape, market):
    tables, fits, cuts = [], [], []
    for k in range(4, 12):
        test, fit, thresholds = fit_one(q, tape, market, k)
        tables.append(test)
        fits.extend(fit)
        cuts.append(thresholds)
    calls = pd.concat(tables, ignore_index=True)
    calls["A"] = calls.K*calls.old
    calls["E"] = issue(calls.t.to_numpy(), calls.old.to_numpy())
    calls["C"] = issue(calls.t.to_numpy(), calls.new.to_numpy())
    return calls, pd.DataFrame(fits), pd.DataFrame(cuts)


def verify_old(calls):
    path = Path(__file__).resolve().parent/"source/lc05_calls.csv"
    check(hashlib.sha256(path.read_bytes()).hexdigest() ==
          "68c295a6bdd7e64565ecd46d2540afc15f4f0da2b3a1934516e3e1fd09059cad", "old lock")
    columns = "t block H L e A a b ap am bp bm".split()
    old = pd.read_csv(path, float_precision="round_trip")
    expected = old[columns]
    shared = calls.loc[calls.K == 1, columns].reset_index(drop=True)
    pd.testing.assert_frame_equal(shared, expected, check_exact=True)
    check(calls.A.sum() == 670 and len(shared) == 12135, "wrong baseline")


def main(folder, arc, out):
    perp, spot = bars(folder, "perp"), bars(folder, "spot")
    q, grid = universe(perp, spot)
    calls, fits, thresholds = forecast(q, perp[(CUT[0]-EPOCH)//M-1:], quotes(arc, perp))
    verify_old(calls)
    out.mkdir()
    for name, frame in (("calls", calls), ("grid", grid), ("fit", fits),
                        ("thresholds", thresholds)):
        save(frame, out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
