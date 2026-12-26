"""Fit and feature verification from primary archives, using a separate Newton solver."""
from hashlib import sha256
import json
import numpy as np
import pandas as pd

from spot.verify_raw import HERE, ROOT, M, CUT, TEST


def solve(m, y, total):
    # Penalized sum of log losses; intercept excluded from the penalty.
    X = np.c_[np.ones(len(m)), m]
    theta = np.zeros(X.shape[1])
    regularizer = np.diag([0.] + [10.*len(y)/total] * m.shape[1])
    for _ in range(60):
        p = 1./(1+np.exp(-(X@theta)))
        grad = X.T@(p-y)+regularizer@theta
        hessian = (X.T * (p*(1-p))) @ X + regularizer
        shift = np.linalg.solve(hessian, grad)
        theta -= shift
        if np.linalg.norm(shift, np.inf) < 5.e-13:
            return theta
    raise AssertionError('Newton iteration limit')


def coefficients(name, x, y, trained, check, weight=None):
    sel = np.flatnonzero(np.asarray(trained) & np.isfinite(x).all(1) & np.isfinite(y).all(1))
    expected_weight = weight or len(sel)
    assert check['total_weight'] == expected_weight and check['n'] == len(sel)
    assert sha256(sel.astype('<i8').tobytes()).hexdigest() == check['training_rows_sha256']
    assert [check['up'], check['down']] == list(y[sel].sum(0))
    mu = x[sel].mean(0)
    sd = np.sqrt(np.mean((x[sel]-mu)**2, axis=0))
    sd[sd == 0] = 1
    np.testing.assert_allclose(mu, check['mean'], atol=2.e-10)
    np.testing.assert_allclose(sd, check['std'], atol=2.e-10)
    z = (x[sel]-mu)/sd
    w = np.array([solve(z, y[sel, k], expected_weight) for k in range(2)])
    error = abs(np.asarray(check['coef'])-w).max()
    assert error < 3.e-6, (name, error)
    # Evaluate positive and reflected inputs separately. No algebraic simplification.
    present = np.isfinite(x).all(1)
    raw = np.nan_to_num(x, nan=0.)

    def margin(coeff):
        def L(values):
            eta = ((values-mu)/sd) @ coeff[:, 1:].T + coeff[:, 0]
            return eta[:, 0]-eta[:, 1]
        return np.where(present, np.rint(5.e7*(L(raw)-L(-raw))), 0).astype(np.int64)
    scores = margin(w)
    locked = margin(np.asarray(check['coef']))
    return scores, locked, float(error)


def net(b, s):
    return 2.*b/(b+s)-1


def u_and_spot(seconds, prior, cash, alerts):
    inputs = pd.read_csv(ROOT/'tape/locked/inputs.csv').set_index('t')
    raw = []
    z = []
    for t, before, a in zip(alerts.index, prior, seconds, strict=True):
        c = cash[t]
        active = a[:90, 7] > 0
        mid, last = (a[:j][active[:j]][-1, 4] for j in (60, 90))
        first = a[:60, 5:7].sum(0)
        second = a[60:90, 5:7].sum(0)
        row = inputs.loc[t]
        assert [row.previous, row.close60, row.buy60, row.sell60, row.close90,
                row.buy30, row.sell30] == [before, mid, *first, last, *second]
        assert row.ready == 1 and alerts.at[t, 'G'] == row.G
        raw.append([row.G/10**8, np.sign(row.G), 1.e4*(last/before-1), 1.e4*(last/mid-1),
                    net(*first), net(*second)])
        z.append([1.e4*(c[4]/c[0]-1), 1.e4*(c[4]/c[3]-1), net(c[5], c[6]), net(c[7], c[8])])
    return np.asarray(raw), np.asarray(z)


def dual(prices):
    d = np.sign(prices[:, 2:] - prices[:, :2])
    return np.c_[d.min(axis=1) == 1, d.max(axis=1) == -1].astype(float)


def truth(alerts, quotes):
    t = alerts.index.to_numpy()
    lab = pd.read_csv(ROOT/'tape/locked/train.csv').set_index('t')
    a, b = (quotes.loc[quotes.lag == lag].set_index('t') for lag in [150, 330])
    idx = np.flatnonzero(t + 2140000 <= CUT)
    np.testing.assert_array_equal(lab.index, t[idx])
    p = np.c_[a.entry, b.entry, a.end, b.end][idx]
    np.testing.assert_array_equal(p, lab[['p150', 'p330', 'p1950', 'p2130']])
    y = np.full((len(t), 2), np.nan)
    y[idx] = dual(p)
    np.testing.assert_array_equal(y[idx], lab[['up', 'down']])
    return y


def ranking(t, arr, test_idx):
    out = []
    for j in np.flatnonzero(test_idx):
        pop = [abs(v) for s, v in zip(t[:j], arr[:j]) if v and s >= t[j] - 120*1440*M]
        n = len(pop)
        le = sum(1 for v in pop if v <= abs(arr[j]))
        keep = n >= 40 and arr[j] != 0 and le >= (n+3)//4
        out.append([n, le, int(keep)])
    return np.array(out)


def fit_checks(alerts, g, seconds, prior, cash, stream, tar, quotes):
    frozen = pd.read_csv(HERE/'locked/decisions.csv').set_index('t')
    weight = json.loads((HERE/'locked/coefficients.json').read_text())
    assert len(frozen) == 665
    t = alerts.index.to_numpy()
    see = t >= TEST
    np.testing.assert_array_equal(frozen.index, t[see])
    np.testing.assert_array_equal(frozen.G, alerts.G[see])
    mask = pd.read_csv(ROOT/'delivery/selection.csv').set_index('t').screen
    np.testing.assert_array_equal(frozen.screen, mask.reindex(t[see], fill_value=0))
    y = truth(alerts, quotes)
    u, s = u_and_spot(seconds, prior, cash, alerts)
    x = s-u[:, 2:]
    old = np.r_[np.full((1, 4), np.nan), s[:-1]] - u[:, 2:]
    meter = {}
    for k, z in [('G', None), ('U', u), ('P', np.c_[u, x[:, :2]]),
                 ('X', np.c_[u, x]), ('Z', np.c_[u, old])]:
        if k == 'G':
            new = exact = alerts.G.values
        else:
            new, exact, err = coefficients(k, z, y, t < CUT, weight[k])
            meter[k] = err
        np.testing.assert_array_equal(np.sign(new[see]), np.sign(frozen[k].values))
        np.testing.assert_allclose(exact[see], frozen[k], atol=1, rtol=0)
        if k != 'Z':
            obs = frozen[[k+'_n', k+'_le', k+'_keep']].values
            np.testing.assert_array_equal(ranking(t, exact, see), obs)
            np.testing.assert_array_equal(ranking(t, new, see)[:, 2], obs[:, 2])
    triples = np.asarray([c[5]+c[7]-c[6]-c[8] for c in (cash[i] for i in t)])
    for pos, neg, raw in [('trend', 'fade', u[:, 2]), ('cash', 'cash_fade', s[:, 0]),
                          ('buy', 'sell', triples)]:
        np.testing.assert_array_equal(frozen[pos], np.sign(raw[see]))
        np.testing.assert_array_equal(frozen[pos], -frozen[neg])
    assert (frozen.long_only == 1).all() and (frozen.short_only == -1).all()
    f0 = pd.read_csv(ROOT/'tape/symmetry/locked/directions.csv')
    np.testing.assert_array_equal(f0.t, frozen.index)
    np.testing.assert_array_equal(f0.F0, np.sign(frozen.U))
    data = np.array(stream)
    uma, spot = data[:, :6], data[:, 6:]
    ret = lambda z: (z[:, 3]/z[:, 0]-1)*10000.
    imb = lambda z: net(z[:, 4], z[:, 5])
    f = np.c_[g.G/1.e8, np.sign(g.G), ret(uma), imb(uma), ret(spot)-ret(uma), imb(spot)-imb(uma)]
    target = np.r_[dual(tar), np.full((665, 2), np.nan)]
    for size in ('small', 'broad'):
        train = (g.index < CUT) & ((g.G_act.values == 1) if size == 'small' else True)
        for feed, j in [('um', 4), ('cash', 6)]:
            k = size+'_'+feed
            new, exact, err = coefficients(k, f[:, :j], target, train, weight[k], 312)
            meter[k] = err
            np.testing.assert_array_equal(np.sign(new[-665:]), np.sign(frozen[k]))
            np.testing.assert_allclose(exact[-665:], frozen[k], rtol=0, atol=1)
    return frozen, meter
