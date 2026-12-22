"""Evaluate calls after forecast lock, always retaining the full opportunity denominator."""
from tape_reclaim import (HERE, NEW, SERIES, D, H, Path, sys, np, pd, gather, read,
                          verify, market)
from grade import events, report
from score import legs_for
from model import outcomes
from judge import path

RULES = ['track', 'edge', 'dual', 'simple', 'guard', 'track2', 'edge2', 'guard2',
         'simple2', 'a1', 'hour', 'long', 'short']


def ledger(tag, b, g):
    k, y = g.venue.iat[0], g.year.iat[0]
    if k == 'okx' or y == 2026:
        return legs_for(k, y, b, g)
    rates = read(HERE/'data/rates.csv' if tag == NEW else gather.DATA/'funding.csv')
    f = rates.set_index('stamp').rate.loc[b.t.iat[0]:b.t.iat[-1]]
    funding = (b.set_index('t').close.loc[f.index]*f).to_dict()
    exits = outcomes(b)
    rows = []
    for r in g.itertuples():
        for s in (1, -1):
            v = path(s, r.j, r.t, b, exits, funding)
            move = s*(b.close.iat[r.j+H]-b.open.iat[r.j+2]) > 0
            rows.append(dict(venue=k, year=y, j=r.j, t=r.t, side=s, right60=move, **v))
    return pd.DataFrame(rows)


def paired(g, days):
    weeks = (g.j//D-275)//7
    count = (days+6)//7
    hit = g.track.eq(g.eligible15)
    old = g.edge.eq(g.eligible15)
    assert not ((hit != old) & ~g.cross).any()
    table = np.zeros((count, 2))
    np.add.at(table, weeks, np.column_stack([g.cross, hit.astype(int)-old.astype(int)]))
    draw = np.random.default_rng(2308).integers(0, count, (10000, count))
    size, gain = table[draw].sum(1).T
    ok = size > 0
    tail = .00625 if days == 360 else .025
    low, high = np.quantile(gain[ok]/size[ok], [tail, 1-tail])
    keep = g.guard != 0
    expected = keep.groupby([weeks, g.track, g.cross]).transform('mean')
    def changes(truth, a, b):
        return int(sum(a == truth)-sum(b == truth))
    return dict(n=len(g), crossed=sum(g.cross), eligible=sum(g.cross & (g.eligible15 != 0)),
                changed=sum(g.edge != g.track), gained=sum(hit & ~old), lost=sum(old & ~hit),
                edge=sum(old & g.cross), track=sum(hit & g.cross), delta=(hit.sum()-old.sum())/sum(g.cross),
                up_change=changes(g.eligible15, g.track.where(g.track == 1), g.edge.where(g.edge == 1)),
                down_change=changes(g.eligible15, g.track.where(g.track == -1), g.edge.where(g.edge == -1)),
                level=1-2*tail, low=low, high=high, discarded=sum(~ok),
                change89=changes(g.eligible89, g.track, g.edge),
                lag2_change=changes(g.eligible15, g.track2, g.edge2),
                retained=keep.sum(), kept_hits=sum(hit & keep), expected_hits=sum(hit*expected),
                silent_hit=sum(hit & ~keep), missing=sum(~g.ready), missing2=sum(~g.ready2))


def states(g):
    high = g.high_cross.eq(1)
    low = g.low_cross.eq(1)
    side = high.astype(int)-low.astype(int)
    return np.select([~g.ready, ~g.cross, high & low, g['read'] == 0, g['read'] == side,
                      g.high_back.eq(1) | g.low_back.eq(1)],
                     ['missing', 'inside', 'both', 'mixed', 'held', 'returned'], 'wick')


def failure(g):
    return np.select([g.first25 < 0, g.first25 < 11, g.touch == 0, g.close_side == 0,
                      g.initial15 == 0, g.eligible15 == 0],
                     ['quiet', 'early', 'ambiguous', 'no_close', 'opposite', 'repriced'], 'eligible')


def run(out):
    verify('DATA', 'FORECASTS')
    calls = read(HERE/'forecasts/calls.csv')
    alerts, ledgers, stats, tests, groups = [], [], [], [], []
    for tag, days in SERIES.items():
        q = calls[calls.segment == tag].reset_index(drop=True)
        b, m, valid, _ = market(tag)
        np.testing.assert_array_equal(b.t.values[q.j], q.t)
        assert valid[q.j].all()
        g = events(q, m)
        g['state'] = states(g)
        g['reason'] = failure(g)
        assert (g.reason.eq('eligible') == g.eligible15.ne(0)).all()
        legs = ledger(tag, b, g).assign(segment=tag)
        alerts.append(g)
        ledgers.append(legs)
        tests.append(dict(segment=tag, **paired(g, days)))
        for name in RULES:
            for rec in report(g.assign(select=1), legs, name):
                if rec['scope'] == 'all':
                    mask = g[name].eq(rec['side']) if rec['side'] else g[name].ne(0)
                    f = g[mask]
                    rec['per_clock'] = rec['per_alert']*len(f)/len(g) if len(f) else 0.
                    for cause in ['quiet', 'early', 'ambiguous', 'no_close', 'opposite', 'repriced']:
                        rec[cause] = sum(f.reason == cause)
                    assert rec['other'] == sum(f.reason != 'eligible')
                    stats.append(dict(segment=tag, **rec))
        for state, a in g.groupby('state'):
            groups.append(dict(segment=tag, state=state, n=len(a), up=sum(a.eligible15 == 1),
                down=sum(a.eligible15 == -1), early=sum(a.reason == 'early'),
                quiet=sum(a.reason == 'quiet'), no_close=sum(a.reason == 'no_close'),
                repriced=sum(a.reason == 'repriced'), silent=sum(a.guard == 0),
                **{key: sum((a[key] != 0) & (a[key] == a.eligible15))
                   for key in ('track', 'edge', 'dual', 'simple', 'guard')}))
        print(tag, len(q), flush=True)
    out.mkdir(exist_ok=False, parents=True)
    for name, rows in [('summary', stats), ('paired', tests), ('states', groups)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'), index=False)
    for name, frames in [('alerts', alerts), ('ledger', ledgers)]:
        pd.concat(frames, ignore_index=True).to_csv(out/(name+'.csv.gz'), index=False,
                                                   compression={'method': 'gzip', 'mtime': 0})
    print(pd.DataFrame(tests)[['segment', 'crossed', 'changed', 'gained', 'lost', 'low', 'high']].round(4))


if __name__ == '__main__':
    run(Path(sys.argv[1]))
