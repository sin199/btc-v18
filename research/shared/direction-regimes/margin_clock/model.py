"""Estimate chronological, separate up/down heads and emit decisions. No test quote table is read."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.special import expit

from .common import (M, START, CUTS, AGES, HERE, check, save, verify, digest, write_json, perp,
                     positions, filehash)
from .clock import bitcoin, exposure

B_NAMES = ["r1", "r5", "r15", "r60", "buy5", "buy15", "loc11", "loc60", "range60"]
X_NAMES = [*B_NAMES, "long15", "short15", "v5", "v60", "v15", "intensity_return"]


def prior_total(x, d, n):
    a = np.r_[0, np.cumsum(x, dtype=np.int64)]
    return a[d]-a[d-n]


def base_x(p, d):
    k = d-1
    close = p[k, 3]
    columns = []
    for n in (1, 5, 15, 60):
        before = p[k-n, 3]
        columns.append(10000.0*(close-before)/before)
    for n in (5, 15):
        total = prior_total(p[:, 4], d, n)
        buy = prior_total(p[:, 5], d, n)
        check(((0 <= buy) & (buy <= total) & (total > 0)).all(), "volume")
        columns.append((2*buy-total)/total)
    for n in (11, 60):
        high = np.lib.stride_tricks.sliding_window_view(p[:, 1], n)[d-n].max(axis=1)
        low = np.lib.stride_tricks.sliding_window_view(p[:, 2], n)[d-n].min(axis=1)
        columns.append(np.divide(close-low, high-low, out=np.full(len(d), .5), where=high > low))
    columns.append(1e4*(high-low)/low)
    result = np.column_stack(columns)
    check(np.isfinite(result).all(), "BTC finite")
    return result


def extended(b, m, d, age):
    idx = d-age

    def g(v):
        return np.sign(v)*np.log1p(abs(v)/100_000_000)

    def net_change(n):
        v = m[idx]-m[idx-n]
        return v[:, 0]-v[:, 1]

    a, h = (m[idx]-m[idx-15]).T
    delta = g(a-h)
    out = np.column_stack([b, g(a), g(h), g(net_change(5)), g(net_change(60)),
                           delta, abs(delta)*b[:, 2]])
    check(np.isfinite(out).all(), "extension finite")
    return out


def clean_training_rows(p, d, k):
    # All accesses are inside the training interval or the historical feature lookback.
    end = k-1440
    part = d[(d >= end-540*1440) & (d+36 <= end)]
    available = (p[:end, 4] > 0).astype(int)
    ok = prior_total(available, part+36, 34) == 34
    return part[ok]


def target(p, d):
    a = p[d+32, 0]-p[d+2, 0]
    b = p[d+35, 0]-p[d+5, 0]
    return np.column_stack([(a > 0) & (b > 0), (a < 0) & (b < 0)]).astype(float)


def standardize(x, mean, scale):
    return np.column_stack((np.ones(len(x)), np.clip((x-mean)/scale, -4., 4.)))


def logit(a, y):
    coef = np.zeros(a.shape[1])
    penalty = np.full(len(coef), 50.)
    penalty[0] = 0.
    for _ in range(40):
        pred = expit(a @ coef)
        grad = a.T @ (pred-y)+penalty*coef
        if abs(grad).max() < 1e-8:
            return coef
        hess = (a.T * (pred*(1.-pred))) @ a + np.diag(penalty)
        coef -= np.linalg.solve(hess, grad)
    raise ArithmeticError("likelihood did not converge")


def estimate(x, y):
    mean = x.mean(axis=0)
    scale = x.std(axis=0)
    scale[scale == 0.] = 1.
    a = standardize(x, mean, scale)
    return dict(mean=mean.tolist(), scale=scale.tolist(),
                up=logit(a, y[:, 0]).tolist(), down=logit(a, y[:, 1]).tolist())


def score(x, fit):
    a = standardize(x, np.asarray(fit["mean"]), np.asarray(fit["scale"]))
    return np.rint((expit(a @ fit["up"])-expit(a @ fit["down"]))*1e8).astype(np.int64)


def block(p, m, eligible, age, k, calls):
    split = (k-START)//M
    train = clean_training_rows(p, eligible, split)
    check(len(train) > 0 and train[-1]+36 <= split-1440, "label gap")
    y = target(p, train)
    b = base_x(p, train)
    base = estimate(b, y)
    full = estimate(extended(b, m, train, age), y)
    key = np.column_stack((START+train*M, y)).astype("<i8")
    facts = dict(age=age, block=k, first=int(START+train[0]*M), last=int(START+train[-1]*M),
                 gap_minutes=int(split-train[-1]-36), n=len(y), up=int(y[:, 0].sum()),
                 down=int(y[:, 1].sum()), cases=digest(key.tobytes()))
    f = dict(B=base, X=full, **facts)
    if len(calls) == 0:
        return facts, f, calls
    d = (calls.d.to_numpy()-START)//M
    b = base_x(p, d)
    valid = calls.margin.to_numpy() == 1
    xs = np.zeros(len(d), dtype=np.int64)
    xs[valid] = score(extended(b[valid], m, d[valid], age), full)
    bs = score(b, base)
    trend = np.sign(b[:, 3]).astype(int)
    pressure = np.sign(calls.net15.to_numpy()).astype(int)
    out = calls.assign(block=k, score_B=bs, score_X=xs, B=np.sign(bs), X=np.sign(xs),
                       fade=-trend, trend=trend, buy=1, sell=-1, net=pressure, opposite=-pressure)
    return facts, f, out


def run(inputs, source, calendar, output):
    verify("INPUTS", "DESIGN", "MARKET", "CALENDAR")
    p, m = perp(inputs), positions(source)
    check(filehash(calendar/"calendar.csv") == filehash(HERE/"calendar/calendar.csv"), "calendar digest")
    roster = pd.read_csv(calendar/"calendar.csv")
    matched = []
    spec = []
    coefs = []
    d = np.arange(10_200, len(p), 5, dtype=np.int64)
    ok, quiet = bitcoin(p, d)
    for age in AGES:
        ready, _ = exposure(m, d, age)
        eligible = d[ok & quiet & ready]
        for k, end in zip(CUTS[:-1], CUTS[1:], strict=True):
            w = roster[(roster.age == age) & (roster.d >= k) & (roster.d < end)]
            facts, f, calls = block(p, m, eligible, age, k, w)
            spec.append(facts)
            coefs.append(f)
            matched.append(calls)
            print(age, k, facts["n"], facts["gap_minutes"], len(w), flush=True)
    all_calls = pd.concat(matched, ignore_index=True)
    check(all_calls[roster.columns].equals(roster), "exact calendar rows")
    output.mkdir()
    save(pd.DataFrame(spec), output/"training.csv")
    write_json(output/"models.json", dict(B=B_NAMES, X=X_NAMES, fits=coefs))
    save(all_calls, output/"calls.csv")
    print("locked", len(all_calls), filehash(output/"calls.csv"))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
