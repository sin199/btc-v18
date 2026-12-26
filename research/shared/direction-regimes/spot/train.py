"""Two fixed directional heads per arm. This module has no evaluation-price dependency."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import warnings
import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression

from spot.source import BEGIN, DAY, END, GAP, STEP, TEST, pinned, require, stamps

PRICE = ['margin', 'side', 'um90', 'um30', 'flow60', 'flow30']
CASH = PRICE + ['gap90', 'gap30']
ALL = CASH + ['gap_flow60', 'gap_flow30']
MINUTE = ['margin', 'side', 'um60', 'flow60']
WITH_CASH = MINUTE + ['gap60', 'gap_flow60']
RANKED = ['G', 'U', 'P', 'X']
SCALE = 100_000_000


def ratio(b, s):
    return (b - s) / np.maximum(b + s, 1)


def ret(end, start):
    return 10000. * (end - start) / np.maximum(start, 1)


def attributes(base, spot):
    require(base.t.equals(spot.t), 'clock mismatch')
    x = pd.DataFrame(dict(margin=base.G * 1.e-8, side=np.sign(base.G)))
    x['um90'] = ret(base.close90, base.previous)
    x['um30'] = ret(base.close90, base.close60)
    price = pd.DataFrame({'90': ret(spot.last90, spot.open1), '30': ret(spot.last90, spot.last60)})
    for span in ('60', '30'):
        x['flow' + span] = ratio(base['buy' + span], base['sell' + span])
        price['flow' + span] = ratio(spot['buy' + span], spot['sell' + span])
    x.loc[base.ready != 1, :] = np.nan
    price.loc[spot.status != 'ok', :] = np.nan
    for key, v in price.items():
        u = x['um' + key if key.isdigit() else key]
        name = 'gap' + key if key.isdigit() else 'gap_' + key
        x[name] = v - u
        x['old_' + name] = v.shift(1) - u
    return x


def attrs60(m):
    x = pd.DataFrame(dict(margin=m.G * 1.e-8, side=np.sign(m.G),
                          um60=ret(m.u_close, m.u_open), flow60=ratio(m.u_buy, m.u_sell)))
    x['gap60'] = ret(m.s_close, m.s_open) - x.um60
    x['gap_flow60'] = ratio(m.s_buy, m.s_sell) - x.flow60
    ok = (m.u_buy + m.u_sell > 0) & (m.s_buy + m.s_sell > 0) & (m.u_open > 0) & (m.s_open > 0)
    x.loc[~ok, :] = np.nan
    return x


def classify(features, y, selected, weight_sum=None):
    x = features.to_numpy('float64')
    ok = np.isfinite(x).all(axis=1)
    fit = np.asarray(selected, bool) & ok & np.isfinite(y).all(axis=1)
    n = int(fit.sum())
    require(n > 0, 'empty training')
    xt = x[fit]
    mu, sd = xt.mean(axis=0), xt.std(axis=0)
    sd[sd == 0.] = 1.
    sample = np.full(n, weight_sum/n) if weight_sum else None
    coef = []
    for label in y[fit].T:
        require(set(label) == {0, 1}, 'constant or invalid training side')
        model = LogisticRegression(solver='lbfgs', C=.1, tol=1.e-11, max_iter=1500)
        with warnings.catch_warnings():
            warnings.simplefilter('error', ConvergenceWarning)
            model.fit((xt - mu)/sd, label, sample_weight=sample)
        coef.append(np.r_[model.intercept_, model.coef_[0]])
    beta = np.array(coef)
    out = np.zeros(len(features), 'int64')
    odd = (x[ok]/sd) @ (beta[0, 1:] - beta[1, 1:])
    require(np.isfinite(odd).all() and abs(odd).max() < 1.e8, 'nonfinite score')
    out[ok] = np.rint(SCALE * odd).astype('int64')
    return out, dict(n=n, total_weight=weight_sum or n, columns=features.columns.tolist(),
                     up=int(y[fit, 0].sum()), down=int(y[fit, 1].sum()), mean=mu.tolist(),
                     std=sd.tolist(), coef=beta.tolist(),
                     training_rows_sha256=sha256(np.flatnonzero(fit).astype('<i8').tobytes()).hexdigest())


def labels_at(t, labels, lags):
    a, b, c, d = lags
    times = np.asarray(t)
    index = np.searchsorted(times, labels.t.values)
    require(labels.t.is_monotonic_increasing and labels.t.is_unique, 'train clock')
    require((labels.t >= BEGIN).all() and np.array_equal(times[index], labels.t), 'unmatched train')
    if d == 2130:
        require((labels.t + 2140000 <= GAP).all(), 'embargo violated')
        for lag in lags:
            wait = labels[f'ms{lag}'] - labels.t - 1000*lag
            require(wait.between(0, 9999).all(), 'not a timely print')
    else:
        require((labels.t + 36*STEP <= GAP).all(), 'minute target too late')
    prices = labels[[f'p{k}' for k in lags]].to_numpy()
    values = prices[:, 2:] - prices[:, :2]
    available = np.isfinite(prices).all(axis=1) & (prices > 0).all(axis=1)
    y = np.full((len(times), 2), np.nan)
    for j, z in enumerate((1, -1)):
        match = (z*values > 0).all(axis=1)
        y[index[available], j] = match[available]
        if d == 2130:
            require(available.all() and np.array_equal(match, labels[['up', 'down'][j]]), 'bad labels')
    return y


def gate(t, scores):
    """Never rank the current observation against itself or anything reported later."""
    t = np.asarray(t)
    scores = np.abs(np.asarray(scores))
    require(np.all(np.diff(t) > 0) and len(t) == len(scores), 'rank input')
    stats = np.zeros((len(t), 3), 'int64')
    for i, start in enumerate(np.searchsorted(t, t - 120 * DAY)):
        past = scores[start:i]
        valid = past[past > 0]
        le = int(np.sum(valid <= scores[i]))
        stats[i] = len(valid), le, int(scores[i] > 0 and len(valid) >= 40 and le*4 >= len(valid))
    return stats


def controls(base, spot):
    um = np.sign(base.close90 - base.previous).where(base.ready == 1, 0)
    spot_move = np.sign(spot.last90 - spot.open1).where(spot.status == 'ok', 0)
    flow = np.sign(spot.buy60 + spot.buy30 - spot.sell60 - spot.sell30).where(spot.status == 'ok', 0)
    return dict(trend=um, fade=-um, cash=spot_move, cash_fade=-spot_move,
                buy=flow, sell=-flow, long_only=1, short_only=-1)


def compute(base, spot, train, minute, target):
    require(base.t.tolist() == stamps() and (base.G != 0).all(), 'clock')
    test = base.t.between(TEST, END-1)
    require(len(train) == 312 and len(target) == 7563, 'training size')
    require(base.loc[base.t + 2140000 <= GAP, 't'].tolist() == train.t.tolist(), 'omitted label')
    require(minute.t.is_monotonic_increasing and minute.t.is_unique, 'minute key')
    require(minute.loc[minute.t < TEST, 't'].tolist() == target.t.tolist(), 'training keys')
    require(minute.loc[(minute.t < TEST) & (minute.G_act == 1), 't'].tolist() == train.t.tolist(),
            'training cohort mismatch')
    require(minute.loc[minute.t >= TEST, 't'].tolist() == base.t[test].tolist(), 'test keys')
    x = attributes(base, spot)
    y = labels_at(base.t, train, (150, 330, 1950, 2130))
    models = {}
    scores = base[['t', 'G', 'screen']].copy()
    for name, cols in [('U', PRICE), ('P', CASH), ('X', ALL),
                       ('Z', PRICE + ['old_' + j for j in ALL[len(PRICE):]])]:
        scores[name], models[name] = classify(x[cols], y, base.t < GAP)
    for name in RANKED:
        scores[[name + f'_{k}' for k in ['n', 'le', 'keep']]] = gate(base.t, scores[name])
    for name, col in controls(base, spot).items():
        scores[name] = col
    scores['has_cash'] = (spot.status == 'ok').astype(int)
    result = scores.loc[test].reset_index(drop=True)
    m = attrs60(minute)
    y60 = labels_at(minute.t, target, (2, 5, 32, 35))
    for tag, mask in [('small', minute.G_act == 1), ('broad', minute.G != 0)]:
        for kind, cols in [('um', MINUTE), ('cash', WITH_CASH)]:
            key = tag + '_' + kind
            raw, models[key] = classify(m[cols], y60, mask & (minute.t < GAP), 312)
            result[key] = raw[minute.t >= TEST]
    require(len(result) == 665 and result.t.max() < END, 'test rows')
    return result, models


def load(folder):
    return [pd.read_csv(x) for x in (pinned('tape/locked/inputs.csv'), folder / 'cash.csv',
                                     pinned('tape/locked/train.csv'), folder / 'minute.csv',
                                     folder / 'targets60.csv')]


def run(folder, out):
    result, models = compute(*load(folder))
    out.mkdir()
    result.to_csv(out / 'decisions.csv', index=False)
    (out / 'coefficients.json').write_text(json.dumps(models, ensure_ascii=False, allow_nan=False,
                                                       sort_keys=True, indent=2) + '\n')
    print('train', {k: v['n'] for k, v in models.items()})
    print('retained (no outcomes)', result[[k + '_keep' for k in RANKED]].sum().to_dict())


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
