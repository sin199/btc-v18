"""LC03. Select analogues from closed bars without consulting prior forecasts."""
from pathlib import Path
import hashlib
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'receipt-flow'))
from market import CUTS, DAY, M, START, dump, minutes, np, pd, quotes, require

K = 256
OLD = {
    'lead-clock': '6be7089888634a68f25990a7db893751d4779c55bb260c2c60c4fde2eff7480d',
    'lead-side': 'a735302f6889d4d362f4e63f94249f3077bd58492da4d825b574d4e2dbd2ed9c',
}


def prior(name, columns):
    path = HERE.parent / name / 'out/calls.csv'
    require(hashlib.sha256(path.read_bytes()).hexdigest() == OLD[name], name)
    return pd.read_csv(path, usecols=columns)


def schedule():
    q = prior('lead-clock', ['t', 'block', 'V'])
    q = q.loc[q.V == 1, ['t', 'block']].reset_index(drop=True)
    require(len(q) == 614 and (q.t.diff().dropna() >= 60*M).all(), 'timeline')
    require((q.t % (5*M) == 0).all(), 'grid')
    require(np.array_equal(q.block, np.searchsorted(CUTS, q.t, side='right')-1), 'blocks')
    return q


def triple(tape, prev):
    high = tape[:, :, 1].max(axis=1)
    low = tape[:, :, 2].min(axis=1)
    close = tape[:, -1, 3]
    vol = tape[:, :, 4].sum(axis=1)
    change = (close/np.maximum(1, prev)-1)*10000
    position = (2*close-high-low)/np.maximum(1, high-low)
    flow = 2*tape[:, :, 5].sum(axis=1)/np.maximum(1, vol)-1
    return change, position, flow


def make_features(perp, spot, times):
    # i is the bar that opens at T. In particular, x[-1] is not a close at T.
    ix = (times-START)//M
    require((times % M == 0).all() and ix.min() >= 61 and
            ix.max() < min(len(perp), len(spot)), 'bar bounds')
    trend = np.where(perp[ix-1, 3] >= perp[ix-61, 3], 1, -1)
    batches = []
    for start in range(0, len(ix), 4096):
        rows = ix[start:start+4096, None] - np.arange(61, -1, -1)
        valid = np.ones(len(rows), bool)
        pre, post = [], []
        for market in (perp, spot):
            a = market[rows]
            valid &= (a[:, :, 4] > 0).all(axis=1)
            for n in (5, 60):
                pre.extend(triple(a[:, -n-1:-1], a[:, -n-2, 3]))
            post.extend(triple(a[:, -1:], a[:, -2, 3]))
            mean = a[:, -61:-1, 4].sum(axis=1) / 60
            post.append(np.log(np.maximum(1, a[:, -1, 4])/np.where(mean > 0, mean, 1)))
        matrix = np.round(np.column_stack(pre+post), 6)
        require(matrix.shape == (len(rows), 20), 'features')
        matrix[~valid] = np.nan
        batches.append(matrix)
    return trend, np.vstack(batches)


def labels(prices, times):
    idx = (times-CUTS[0])//M
    require(idx.min() >= 0 and idx.max()+36 < len(prices), 'label bounds')
    out = []
    for lag in [3, 6]:
        a, b = prices[idx+lag], prices[idx+lag+30]
        out.append(np.where((a > 0) & (b > 0), np.sign(b-a), np.nan))
    return np.column_stack(out)


def nearest(dist, k=K):
    # Input order is increasing UTC T. Include the earliest ties at the cutoff.
    r = np.round(dist, 8)
    cap = np.partition(r, k-1)[k-1]
    closer = np.flatnonzero(r < cap)
    keep = np.r_[closer, np.flatnonzero(r == cap)[:k-len(closer)]]
    return keep[np.lexsort((keep, r[keep]))], cap


def side(votes, trend):
    total = sum(votes)
    return int(np.sign(total)) if total else -int(trend)


def forecast(perp, spot, prices, q):
    grid = np.arange(CUTS[0], CUTS[11]-7*DAY, 5*M)
    group, x = make_features(perp, spot, grid)
    y = labels(prices, grid)
    eligible = np.isfinite(x).all(axis=1) & np.isfinite(y).all(axis=1)
    trend, test = make_features(perp, spot, q.t.to_numpy())
    fallback = ~np.isfinite(test).all(axis=1)
    # For both rivals, the sole outputs in the invalid-data case are -trend.
    calls = q.assign(trend=trend, fallback=fallback.astype(int))
    neighbors = {name: np.zeros((len(q), K), dtype=np.int64) for name in ('B', 'Y')}
    summaries = []
    for name in neighbors:
        calls[name] = -trend
        calls[name+'3'] = calls[name+'6'] = 0
        calls[name+'radius'] = -1.0
    for b in range(4, 12):
        cut = CUTS[b]
        for orient in (1, -1):
            keep = eligible & (group == orient) & (grid >= CUTS[b-4]) & (grid < cut-7*DAY)
            t, train, target = grid[keep], x[keep], y[keep]
            require(len(t) >= K and t[-1]+36*M+10000 < cut, 'training time')
            summaries.append(dict(block=b, trend=orient, n=len(t), first=t[0], last=t[-1], cut=cut))
            scale = train.std(axis=0)
            scale[scale == 0] = 1
            positions = np.flatnonzero((q.block.to_numpy() == b) & (trend == orient) & ~fallback)
            for j in positions:
                squares = np.square((train-test[j])/scale)
                past = squares[:, :12].sum(axis=1)
                for name, dist in [('B', past), ('Y', past+squares[:, 12:].sum(axis=1))]:
                    pick, radius = nearest(dist)
                    neighbors[name][j] = t[pick]
                    votes = target[pick].sum(axis=0).astype(int)
                    calls.loc[j, [name+'3', name+'6']] = votes
                    calls.loc[j, name+'radius'] = radius
                    calls.loc[j, name] = side(votes, orient)
    for times in neighbors.values():
        require((times[~fallback] > 0).all(), 'unfilled')
    return calls, pd.DataFrame(summaries), neighbors


def controls(calls):
    # Attach prior signs only after both sets of predictions have been chosen.
    x = prior('lead-side', ['t','X','P'])
    g = prior('lead-clock', ['t','V','side','fade','d1'])
    g = g[g.V == 1].reset_index(drop=True)
    require(x.t.equals(calls.t) and g.t.equals(calls.t), 'timestamps differ')
    calls = calls.assign(X=x.X, G=g.side, U=1, D=-1)
    calls['agree'] = ((x.X == x.P) & (x.X == g.side) & (x.X == g.fade) & (x.X == g.d1)).astype(int)
    require(calls.agree.sum() == 560, 'consensus')
    return calls[['t','block','Y','B','X','G','U','D','agree','trend','fallback',
                  'B3','B6','Y3','Y6','Bradius','Yradius']]


def main(bars, arc, dest):
    dest = Path(dest)
    dest.mkdir()
    perp, spot = (minutes(bars, key) for key in ('perp', 'spot'))
    calls, fits, times = forecast(perp, spot, quotes(arc, perp)[0], schedule())
    dump(controls(calls), dest, 'calls')
    dump(fits, dest, 'fit')
    np.savez_compressed(dest/'neighbors.npz', **times)


if __name__ == '__main__':
    main(*sys.argv[1:])
