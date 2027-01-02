"""LC11N. Direct, two-sided fit. No archived paper scores or prior experiment results as inputs."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.special import expit

from data import M, DAY, CUT, EPOCH, check, bars, quotes, save

H = 60*M
START = CUT[0]-30*DAY
LOOKBACK = 720
RANK = 12


def features(spot):
    times = np.arange(START+H, CUT[-1]+H, H)
    price = pd.Series(spot[(times-EPOCH)//M-1, 3]/100, index=times)
    check(price.gt(0).all(), "nonpositive close")
    window = price.rolling(24)
    delta = price.diff()
    up = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    dn = (-delta).clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    frame = pd.DataFrame(dict(ret=price.pct_change(), z=(price-window.mean())/window.std(),
                              rsi=100-100/(1+up/(dn+1e-12))))
    x = frame.loc[CUT[0]:CUT[-1]-H]
    check(np.isfinite(x.to_numpy()).all() and (window.std().loc[x.index] > 0).all(), "feature")
    return x


def train_labels(price, times, boundary):
    check(times[0] >= CUT[0] and times[-1]+36*M < boundary-7*DAY, "training gap")
    i = (times-CUT[0])//M
    entries = i[:, None]+[2, 5]
    a, b = price[entries], price[entries+30]
    keep = (np.minimum(a, b) > 0).all(axis=1)
    y = np.column_stack([(b > a).all(axis=1), (b < a).all(axis=1)])
    return keep, y[keep].astype(float)


def fit(x, y):
    beta = np.zeros(4)
    penalty = np.array([0., .1, .1, .1])
    for _ in range(30):
        p = expit(x @ beta)
        grad = x.T @ (p-y)/len(y)+penalty*beta
        if np.max(np.abs(grad)) < 1e-12:
            return beta
        hessian = (x.T*(p*(1-p))) @ x/len(y)+np.diag(penalty)
        beta -= np.linalg.solve(hessian, grad)
    raise ArithmeticError("non-convergence")


def decide(spread):
    past = np.lib.stride_tricks.sliding_window_view(spread, LOOKBACK+1)[:, :-1]
    split = np.partition(past, [RANK-1, LOOKBACK-RANK], axis=1)
    low, high = split[:, RANK-1], split[:, -RANK]
    now = spread[LOOKBACK:]
    fire = ((now > 0) & (now >= high)) | ((now < 0) & (now <= low))
    return low, high, fire


def month(x, price, start, end):
    train = np.arange(start-365*DAY, start-7*DAY, H)
    valid, target = train_labels(price, train, start)
    u = x.loc[train[valid]].to_numpy()
    mean, std = u.mean(axis=0), u.std(axis=0)
    check((std > 0).all() and len(u) > 8000, "unusable training data")

    def design(raw):
        return np.column_stack([np.ones(len(raw)), (raw-mean)/std])

    train_x = design(u)
    params = np.stack([fit(train_x, y) for y in target.T])
    accounting = dict(start=start, end=end, first=train[0], last=train[-1],
                      n=len(u), excluded=(~valid).sum(), both_up=int(target[:, 0].sum()),
                      both_down=int(target[:, 1].sum()))
    for name, values in (("mu", mean), ("sd", std), ("long", params[0]), ("short", params[1])):
        accounting.update({name+str(j): v for j, v in enumerate(values)})

    times = np.arange(start-LOOKBACK*H, end, H)
    probabilities = expit(design(x.loc[times].to_numpy()) @ params.T)
    spread = (probabilities[:, 0]-probabilities[:, 1]).round(9)
    low, high, fire = decide(spread)
    now = spread[LOOKBACK:]
    predictions = pd.DataFrame(dict(t=times[LOOKBACK:], start=start, score=now, low=low, high=high,
                                    direction=np.sign(now).astype(int), send=fire.astype(int)))
    return accounting, predictions


def main(folder, arc, dest):
    x = features(bars(folder, "spot"))
    price = quotes(arc, bars(folder, "perp"))[0]
    limits = pd.date_range("2024-12", "2026-12", freq="MS", tz="UTC").asi8//1_000_000
    results = [month(x, price, a, b) for a, b in zip(limits, limits[1:])]
    lock = pd.concat([p for _, p in results], ignore_index=True)
    check(np.array_equal(lock.t, np.arange(CUT[4], CUT[-1], H)), "test coverage")
    dest.mkdir()
    save(pd.DataFrame(row for row, _ in results), dest, "fit")
    save(lock, dest, "predictions")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
