"""LC02. Fit without reading the old direction or old outcome tables."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'receipt-flow'))
from market import CUTS, DAY, M, START, dump, minutes, np, pd, quotes, require

SCHEDULE = HERE.parent / 'lead-clock/out/calls.csv'
WINDOWS = (5, 15, 60, 240)
LAGS = (2, 5)


def schedule():
    table = pd.read_csv(SCHEDULE, usecols=['t', 'block', 'V'])
    q = table.loc[table.V == 1, ['t', 'block']].reset_index(drop=True)
    require(len(q) == 614 and (q.t.diff().iloc[1:] >= 60*M).all(), 'fixed V')
    require((q.t % (5*M) == 0).all(), 'off grid')
    require(np.array_equal(q.block, np.searchsorted(CUTS, q.t, side='right')-1), 'block')
    require(sorted(q.block.unique()) == list(range(4, 12)), 'test months')
    return q


def one_market(bars):
    # bars[:, -1] ends at T. A gap invalidates the complete paired row later.
    good = (bars[:, :, 4] > 0).all(axis=1)
    close = bars[:, -1, 3]
    full = bars[:, -240:, 4].sum(axis=1)
    floats, returns, flow = [], [], []
    for n in WINDOWS:
        h = bars[:, -n:]
        hi, lo = h[:, :, 1].max(axis=1), h[:, :, 2].min(axis=1)
        qty = h[:, :, 4].sum(axis=1)
        r = 10000*(close/np.maximum(1, bars[:, -n-1, 3])-1)
        p = (2*close-hi-lo)/np.maximum(1, hi-lo)
        f = 2*h[:, :, 5].sum(axis=1)/np.maximum(1, qty)-1
        floats.extend((r, p, f))
        if n < 240:
            floats.append(f*np.log(240*np.maximum(1, qty)/(n*np.maximum(1, full))))
        returns.append(r)
        flow.append(f)
    return floats, np.column_stack(returns), np.column_stack(flow), good


def features(perp, spot, times):
    idx = (times-START)//M
    require((times % M == 0).all() and idx.min() >= 241 and
            idx.max() <= min(len(perp), len(spot)), 'history')
    results = []
    for start in range(0, len(idx), 2048):
        take = idx[start:start+2048, None] - np.arange(241, 0, -1)
        a, r, f, ok = one_market(perp[take])
        b, s, g, ok_spot = one_market(spot[take])
        spread = []
        for dr, df in zip((s-r).T, (g-f).T):
            spread.extend((dr, df, dr*abs(df)))
        x = np.column_stack(a+b+spread)
        require(x.shape[1] == 42 and np.isfinite(x).all(), 'feature matrix')
        x[~(ok & ok_spot)] = np.nan
        results.append(np.round(x, 6))
    return np.vstack(results)


def labels(prices, times):
    rows = (times-CUTS[0])//M
    require(rows.min() >= 0 and rows.max()+35 < len(prices), 'label bounds')
    y = []
    for lag in LAGS:
        x, end = prices[rows+lag], prices[rows+lag+30]
        y.append(np.where((x > 0) & (end > 0), np.sign(end-x), np.nan))
    return np.column_stack(y)


def regress(x, y, test):
    scale = np.sqrt((x*x).mean(axis=0))
    require((scale > 0).all(), 'zero scale')
    z = x/scale
    w = np.linalg.solve(z.T@z + (.1*len(z))*np.eye(z.shape[1]), z.T@y)
    return (test/scale)@w, scale, w


def fit(perp, spot, prices, calls):
    # All features are trailing. A training row can only enter a later fold
    # after its last target has matured and the prescribed embargo is respected.
    grid = np.arange(CUTS[0], CUTS[11]-7*DAY, 5*M)
    x = features(perp, spot, grid)
    y = labels(prices, grid)
    valid = np.isfinite(x).all(axis=1) & np.isfinite(y).all(axis=1)
    test = features(perp, spot, calls.t.to_numpy())
    require(np.isfinite(test).all(), 'incomplete V history')
    fits, coef = [], []
    for b in range(4, 12):
        keep = valid & (grid >= CUTS[b-4]) & (grid < CUTS[b]-7*DAY)
        train = grid[keep]
        sel = calls.block == b
        t = calls.t[sel]
        require(train[-1] < CUTS[b]-7*DAY and
                train[-1]+35*M+10000 < CUTS[b] <= t.min(), 'embargo')
        for model, dim in [('X', 42), ('P', 15)]:
            pred, scale, w = regress(x[keep, :dim], y[keep], test[sel, :dim])
            for j, lag in enumerate(LAGS):
                calls.loc[sel, f'score_{model}{lag}'] = pred[:, j]
            calls.loc[sel, model] = np.where(pred.sum(axis=1) >= 0, 1, -1)
            fits.append(dict(block=b, model=model, n=len(train), first_train=train[0],
                             last_train=train[-1], first_test=t.min(), last_test=t.max(),
                             n_test=sel.sum()))
            for i in range(dim):
                coef.append(dict(block=b, model=model, index=i, scale=scale[i],
                                 w2=w[i, 0], w5=w[i, 1]))
    require(np.isfinite(calls.to_numpy()).all(), 'prediction')
    calls[['X', 'P']] = calls[['X', 'P']].astype(int)
    return calls, pd.DataFrame(fits), pd.DataFrame(coef)


def main(folder, arc, dest):
    require(not dest.exists(), 'use a new directory')
    perp = minutes(folder, 'perp')
    spot = minutes(folder, 'spot')
    result = fit(perp, spot, quotes(arc, perp)[0], schedule())
    dest.mkdir()
    for name, frame in zip(['calls', 'fit', 'coefficients'], result):
        dump(frame, dest, name)


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
