"""Decision-time scores only. No future event, funding or exit ledger imports."""
from tape_reclaim import (HERE, NEW, SERIES, D, H, SCALE, Path, sys, np, pd,
                          verify, market, prefix, calendar)
from model_flow import PRICE, fit_model, direction
from label import persistent
from model import save

LEVEL = [s+'_'+v for s in ('high', 'low') for v in ('cross', 'extent', 'end')]
ORDER = [s+'_'+v for s in ('high', 'low') for v in ('age', 'accepted', 'back')]
KEYS = ['dual', 'edge', 'track', 'edge2', 'track2']


def classify(wick, close, side, width):
    # All differences are already signed with positive pointing out of the prior band.
    start = (wick > 0).argmax(axis=1)
    crossed = wick.max(axis=1) > 0
    outside = close > 0
    end = outside[:, -3:].sum(axis=1)
    side_vote = np.where(end == 3, side, np.where(end == 0, -side, 0))
    size = wick.shape[1]
    edge = [crossed, np.maximum(wick.max(1), 0)/width, crossed*close[:, -1]/width]
    order = [crossed*(size-start)/size, outside.mean(1), outside.any(1) & (end == 0)]
    return edge, order, np.where(crossed, side_vote, 0)


def paths(b, m, offset, lag):
    assert lag in (1, 2) and len(m) == 5*len(b)
    win = np.lib.stride_tricks.sliding_window_view
    width = 15-lag
    # First computable row is index 14. Reference bars 0..11, observation begins at minute 60.
    high = win(np.rint(b.high.to_numpy()*SCALE).astype('int64'), 12)[:-3].max(1)
    low = win(np.rint(b.low.to_numpy()*SCALE).astype('int64'), 12)[:-3].min(1)
    floor = np.rint(b.close.to_numpy()[11:-3]*SCALE)/10000
    span = np.maximum(high-low, floor)
    assert (span > 0).all()
    slices = [win(m[60:, i], width)[::5].astype('int64') for i in (1, 2, 3)]
    assert len(slices[0]) == len(span)
    a, c, u = classify(slices[0]-high[:, None], slices[2]-high[:, None], 1, span)
    d, e, v = classify(low[:, None]-slices[1], low[:, None]-slices[2], -1, span)
    both = a[0] & d[0]
    reading = np.where(both, 0, u+v)
    z = np.full((len(b), 13), np.nan)
    z[14:] = np.column_stack(a+d+c+e+[reading])
    z[14:][~win(b.volume.to_numpy() > 0, 15).all(1)] = np.nan
    return z[offset:]


def inputs_for(tag, b, m, x):
    history, minutes, offset = prefix(tag, b, m)
    tables = {'dual': x[PRICE].values}
    signs = {}
    for lag, ext in [(1, ''), (2, '2')]:
        p = paths(history, minutes, offset, lag)
        tables['track'+ext] = np.column_stack([tables['dual'], p[:, :-1]])
        tables['edge'+ext] = tables['track'+ext][:, :len(PRICE)+len(LEVEL)]
        signs[ext] = p[:, -1]
    return tables, signs


def fit(day, tables, valid, m):
    cut = (day-60)*D
    ix = np.arange((day-275)*D, cut-H)
    ok = np.isfinite(tables['track'][ix]).all(1) & np.isfinite(tables['track2'][ix]).all(1)
    j = ix[valid[ix] & ok]
    assert j[-1]+H < cut
    y = persistent(m[:cut*5], j)[0]
    model = dict(block=int(day), first=int(j[0]), last=int(j[-1]), n=len(j),
                 columns=PRICE+LEVEL+ORDER)
    for key in KEYS:
        model[key] = fit_model(tables[key][j], y)
    return model


def issue(model, rows, tables, signs):
    g = rows.copy()
    j = g.j.values
    assert model['block']*D <= j.min() <= j.max() < (model['block']+30)*D
    g['dual'], p = direction(model['dual'], tables['dual'][j], g.a1.values)
    g['dual_margin'] = p[:, 0]-p[:, 1]
    for ext in ('', '2'):
        z = tables['track'+ext][j, len(PRICE):]
        g[[key+ext for key in LEVEL+ORDER]] = z
        good = np.isfinite(z).all(1)
        cross = good & ((z[:, 0] == 1) | (z[:, 3] == 1))
        g['ready'+ext], g['cross'+ext] = good, cross
        for key in ['edge'+ext, 'track'+ext]:
            side = g.dual.to_numpy().copy()
            margin = np.full(len(j), np.nan)
            if cross.any():
                vote, p = direction(model[key], tables[key][j[cross]], g.a1.values[cross])
                side[cross], margin[cross] = vote, p[:, 0]-p[:, 1]
            g[key] = side
            g[key+'_margin'] = margin
        vote = np.where(good, signs[ext][j], 0).astype(int)
        g['read'+ext] = vote
        g['simple'+ext] = np.where(vote == 0, g.dual, vote)
        g['guard'+ext] = np.where(cross & (vote != g['track'+ext]), 0, g['track'+ext])
    return g


def run(out):
    verify('DATA')
    weights = out/'weights'
    weights.mkdir(parents=True, exist_ok=False)
    all_rows = []
    for tag, days in SERIES.items():
        b, m, valid, x = market(tag)
        calls = calendar(tag, b, x, valid, out)
        tables, signs = inputs_for(tag, b, m, x)
        assert len(b) == (275+days)*D and list(calls.block.unique()) == list(range(275, 275+days, 30))
        frames = []
        for day, g in calls.groupby('block'):
            model = fit(day, tables, valid, m)
            save(weights/f'{tag}-{day}.json', model)
            frames.append(issue(model, g, tables, signs))
        q = pd.concat(frames, ignore_index=True)
        np.testing.assert_array_equal(q.t, calls.t)
        if tag != NEW:
            np.testing.assert_array_equal(q.dual, q.original)
        print(tag, len(q), 'crossed', sum(q.cross), 'flips', sum(q.track != q.edge),
              'silent', sum(q.guard == 0), 'missing', sum(~q.ready), flush=True)
        all_rows.append(q)
    df = pd.concat(all_rows, ignore_index=True)
    assert not df.duplicated(['venue', 't']).any()
    df.to_csv(out/'calls.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
