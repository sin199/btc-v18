"""LC06. Rolling forecasts on the frozen A clock, without reading LC05 outcomes."""
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from data import M, DAY, EPOCH, CUT, bars, quotes, check, save
from events import FEATURES, pool

HERE = Path(__file__).resolve().parent
CLOCK_SHA = "68c295a6bdd7e64565ecd46d2540afc15f4f0da2b3a1934516e3e1fd09059cad"
KEY = "t block H L e".split()
PARTS = [f"{m}{n}_{s}" for m in ("p", "s") for n in (60, 240)
         for s in ("gap", "sign", "interaction")]
CONTROL = [*FEATURES, *PARTS]
FULL = CONTROL + ["delta_" + x for x in PARTS]


def clock(q):
    path = HERE / "source/lc05_calls.csv"
    check(hashlib.sha256(path.read_bytes()).hexdigest() == CLOCK_SHA, "LC05 fingerprint")
    old = pd.read_csv(path)
    check(old[KEY].equals(q.loc[q.block >= 4, KEY].reset_index(drop=True)), "candidate grid")
    keep = old.loc[old.A == 1]
    check(len(keep) == 670 and keep.t.diff().dropna().ge(60*M).all(), "A clock")
    return keep[KEY].assign(A=keep.a, D=keep.b, F=-keep.e, G=keep.e)


def profile(tape, i, n):
    """Three unit means and three volume-minus-unit means. Never access tape[i]."""
    check(i.min() >= n and i.max() <= len(tape), "profile bounds")
    indices = i[:, None] + np.arange(-n, 0)
    h, l, c, q, b = (tape[indices, k] for k in (1, 2, 3, 4, 5))
    valid = (q > 0).all(axis=1)
    p = 3*c[:, -1:]
    distance = p-h-l-c
    side = np.sign(distance)
    q = np.where(valid[:, None], q, 1)
    z = 10000*distance / np.where(valid[:, None], p, 1)
    stats = (z, side, side*(2*b/q-1))
    unit = np.column_stack([x.mean(axis=1) for x in stats])
    weighted = np.column_stack([np.average(x, weights=q, axis=1) for x in stats])
    values = np.column_stack([unit, weighted-unit]).round(6)
    values[~valid] = np.nan
    return values


def augment(q, perp, spot):
    i = (q.t.to_numpy()-EPOCH)//M
    pieces = [profile(data, i, n) for data in (perp, spot) for n in (60, 240)]
    z = np.column_stack([v[:, part] for part in (slice(3), slice(3, 6)) for v in pieces])
    q = q.copy()
    q[FULL[len(FEATURES):]] = z
    q["complete"] = np.isfinite(z).all(axis=1)
    return q


def target(t, prices, cutoff):
    check((t < cutoff-7*DAY).all() and (t >= CUT[0]).all(), "embargo")
    i = (t-CUT[0])//M
    index = i[:, None]+[2, 32, 5, 35]
    check((CUT[0]+(index[:, -1]+1)*M <= cutoff).all(), "unsettled target")
    x = prices[index]
    values = np.sign(x[:, 1::2]-x[:, ::2]).mean(axis=1)
    return np.where((x > 0).all(axis=1), values, np.nan)


def ridge(x, y, test):
    center, sd = x.mean(axis=0), x.std(axis=0)
    sd[sd == 0] = 1
    a = (x-center)/sd
    beta = np.linalg.solve(a.T@a + 0.1*len(x)*np.eye(a.shape[1]), a.T@(y-y.mean()))
    return (((test-center)/sd)@beta+y.mean()).round(10)


def route(pred, original):
    return np.where(pred > 0, 1, np.where(pred < 0, -1, original))


def forecast(q, times, prices):
    fits, predictions = [], []
    for k in range(4, 12):
        train = q[(q.t >= CUT[k-4]) & (q.t < CUT[k]-7*DAY)].copy()
        train["y"] = target(train.t.to_numpy(), prices, CUT[k])
        z = times.loc[times.block == k].merge(q[KEY+FULL+["complete"]], on=KEY,
                                             how="left", validate="one_to_one")
        check(z.complete.notna().all(), "missing test row")
        z["fallback"] = (~z.complete).astype(int)
        for e in (1, -1):
            candidates = train[train.e == e]
            ready = candidates[candidates.complete & candidates.y.notna()]
            check(len(ready) >= 150, "insufficient train data")
            test = (z.e == e) & z.complete
            for model, cols in (("U", CONTROL), ("V", FULL)):
                values = ridge(ready[cols].to_numpy(), ready.y.to_numpy(),
                               z.loc[test, cols].to_numpy())
                check(np.isfinite(values).all(), "invalid fit")
                z.loc[test, model.lower()+"_score"] = values
                fits.append(dict(block=k, e=e, model=model, features=len(cols),
                                 pool=len(candidates), missing_window=(~candidates.complete).sum(),
                                 missing_label=candidates.y.isna().sum(), n=len(ready),
                                 first=ready.t.min(), last=ready.t.max(), start=CUT[k],
                                 mean_target=ready.y.mean(), predictions=test.sum()))
        predictions.append(z)
    result = pd.concat(predictions, ignore_index=True)
    check(np.array_equal(result.t, times.t), "all signals in order")
    for arm in ("U", "V"):
        score = result[arm.lower()+"_score"]
        check(score.isna().equals(result.fallback.eq(1)), "unexpected abstention")
        result[arm] = route(score, result.A)
    result["S"] = np.where((result.U == 1) & (result.V == 1), 1, result.A)
    return result[KEY+list("ADFGUVS")+["u_score", "v_score", "fallback"]], pd.DataFrame(fits)


def main(folder, arc, out):
    perp, spot = bars(folder, "perp"), bars(folder, "spot")
    q, grid = pool(perp, spot)
    frozen = clock(q)
    calls, fits = forecast(augment(q, perp, spot), frozen, quotes(arc, perp)[0])
    out.mkdir()
    for name, frame in (("calls", calls), ("grid", grid), ("fit", fits)):
        save(frame, out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
