"""Calibrate the competing risk scores and measure paired out-of-sample loss."""
from build import BAR_MS, D, N, START, T
from signals import logistic

import numpy as np
import pandas as pd
from scipy.special import expit, logit, ndtr
from sklearn.metrics import roc_auc_score

MODELS = ('base', 'distance', 'danger_only', 'G', 'Gplus')


def design(bars, candidates):
    """Compute controls through the review close. No forward labels here."""
    s = candidates.side.to_numpy()
    j = candidates.i.to_numpy() + 1
    c = bars[:, 4]
    line = candidates.limit.to_numpy()
    a = 1e4 * s * np.log(c[j-1] / line)
    d = 1e4 * s * np.log(c[j] / line)
    assert (a > 0).all() and (d > 0).all()

    def rms(n):
        window = c[j[:, None] + np.arange(-n, 1)]
        changes = 1e4 * np.diff(np.log(window), axis=1)
        return np.maximum(.1, np.sqrt(np.mean(changes**2, axis=1)))

    v12, v288 = rms(12), rms(288)
    z = np.minimum(d / (np.sqrt(5) * v12), 10)
    gap = ((d-a) / a).clip(-10, 10)
    span = np.minimum(1e4 * np.log(bars[j, 2] / bars[j, 3]) / a, 10)
    X = np.column_stack([np.log(a), np.log(d), np.log(v12), np.log(v288),
                         gap, abs(gap), span, s, z, 2*ndtr(-z)])
    assert np.isfinite(X).all()
    return X


def touches(bars, rows):
    s = rows.side.to_numpy()
    j = rows.i.to_numpy() + 1
    line = rows.limit.to_numpy()
    closes = bars[j[:, None] + np.arange(1, 6), 4]
    return s[:, None] * (closes - line[:, None]) <= 0


def fit(bars, rows):
    q = rows[rows.valid & ((rows.i + 6 < START) |
                          ((rows.i >= START) & (rows.i + 6 < N)))].copy()
    q = q.reset_index(drop=True)
    train = np.flatnonzero(q.i.to_numpy() < START)
    test = np.flatnonzero(q.i.to_numpy() >= START)
    assert q.i.is_monotonic_increasing and q.i.is_unique
    assert q.i.iloc[train].max() + 6 < START <= q.i.iloc[test].min()
    X = design(bars, q)
    danger = q.danger.to_numpy()[:, None]
    y = touches(bars[:START], q.iloc[train]).any(axis=1)
    rate = y.mean()
    assert 0 < rate < 1
    q['base'] = rate
    models = dict(distance=X[:, -2:], danger_only=danger, G=X,
                  Gplus=np.column_stack([X, danger]))
    for name, x in models.items():
        # The label array has no element for a test candidate.
        q[name] = expit(logistic(x, y, train, np.arange(len(q)), .1))
    cuts = np.quantile(q.G.iloc[train], [.2, .4, .6, .8])
    detail = dict(train_n=len(train), test_n=len(test), train_last_end=int(q.i.iloc[train].max()+6),
                  test_first=int(q.i.iloc[test].min()), rate=rate,
                  **{f'q{n}': value for n, value in enumerate(cuts, 1)})
    q = q.iloc[test].copy()
    q['day'] = q.i // D
    q['j'] = q.i + 1
    q['at'] = T + (q.j + 1) * BAR_MS
    q['stratum'] = np.searchsorted(cuts, q.G, side='right') + 1
    q['high'] = q.danger >= .32
    q['high_G'] = logit(q.G) - logit(rate) >= .32
    q['high_Gplus'] = logit(q.Gplus) - logit(rate) >= .32
    # Outcomes are joined after the scores, flags and control strata are frozen.
    hit = touches(bars, q)
    q['touched'] = hit.any(axis=1)
    q['first'] = np.where(q.touched, hit.argmax(axis=1)+1, 0)
    q['right'] = q.side * (bars[q.i + 6, 4] - bars[q.j, 4]) > 0
    return q, detail


def scores(q):
    parts = {'all': q, 'long': q[q.side == 1], 'short': q[q.side == -1]}
    for start in (275, 305, 335):
        parts[str(start)] = q[q.day.between(start, start+29)]
    for part, rows in parts.items():
        y = rows.touched.to_numpy(dtype=int)
        for name in MODELS:
            p = rows[name].to_numpy()
            lp = p.clip(1e-15, 1-1e-15)
            yield dict(part=part, model=name, n=len(y), actual=y.mean(), predicted=p.mean(),
                       brier=np.mean((p-y)**2), logloss=-np.mean(y*np.log(lp)+(1-y)*np.log1p(-lp)),
                       auc=roc_auc_score(y, p) if len(np.unique(y)) == 2 else np.nan)


def paired(q):
    """Resample candidate days, preserving within-day dependence and pairings."""
    changes = (q.G-q.touched)**2 - (q.Gplus-q.touched)**2
    totals = np.bincount(q.day-275, weights=changes, minlength=90)
    counts = np.bincount(q.day-275, minlength=90)
    first = np.random.default_rng(170103).integers(0, 90, size=(10000, 13, 1))
    days = ((first+np.arange(7)) % 90).reshape(10000, -1)[:, :90]
    n = counts[days].sum(axis=1)
    draws = totals[days].sum(axis=1)[n > 0] / n[n > 0]
    lo, hi = np.quantile(draws, [.0125, .9875])
    return dict(n=len(q), delta=changes.mean(), lo=lo, hi=hi, valid=len(draws),
                improved=len(draws) >= 9900 and lo > 0)


def profiles(q):
    for stratum in range(6):
        cell = q[q.stratum == stratum] if stratum else q
        for high in [False, True]:
            r = cell[cell.high == high]
            both = r.touched & r.right
            yield dict(stratum=stratum, high=high, n=len(r), touched=r.touched.sum(),
                       rate=r.touched.mean(), first_bar=(r['first'] == 1).sum(),
                       right=r.right.sum(), accuracy=r.right.mean(), recovered=both.sum(),
                       G=r.G.mean(), Gplus=r.Gplus.mean())
