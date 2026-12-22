"""Descriptive diagnostics after scoring. Uses only locked outputs, never changes votes."""
from math import comb
from tape_reclaim import Path, HERE, sys, read, verify, np, pd, D


def matched(g):
    # Uniform subsets within each pre-specified stratum. No Bernoulli approximation.
    selected = g.guard != 0
    hit = g.track == g.eligible15
    prob = np.array([1.])
    for _, rows in g.groupby([(g.j//D-275)//7, 'track', 'cross']):
        n = len(rows)
        k = int(selected.loc[rows.index].sum())
        h = int(hit.loc[rows.index].sum())
        local = [comb(h, j)*comb(n-h, k-j)/comb(n, k) for j in range(k+1)]
        prob = np.convolve(prob, local)
    return prob


def describe(name, g, prob):
    np.testing.assert_allclose(prob.sum(), 1., rtol=0, atol=1e-10)
    y = g.eligible15
    kept = g.guard != 0
    held = g.state == 'held'
    assert ((g.simple[held] == g['read'][held]) & g['read'][held].ne(0)).all()
    win = g.track.eq(y)
    lead = g.loc[win, ['first25', 'minute25']].min(axis=1)-.25
    assert lead.min() >= 10
    low, high = np.searchsorted(prob.cumsum(), [.025, .975])
    return dict(segment=name, sent=sum(kept), hits=sum(kept & win),
           expectation=prob@np.arange(len(prob)), reference_low=low, reference_high=high,
           silent=sum(~kept), silent_hit=sum(~kept & win), silent_early=sum(~kept & g.reason.eq('early')),
           track_lead_median_min=lead.median(), held=sum(held), held_active=sum(held & y.ne(0)),
           held_hits=sum(held & (g.simple == y)), hour_hits=sum(held & (g.hour == y)),
           agreements=sum(held & (g.simple == g.hour)))


def run(out):
    verify('DATA', 'FORECASTS', 'RESULTS', 'CHECKS', 'TRANSFER', 'EXT_RESULTS')
    f = read(HERE/'results/alerts.csv.gz')
    pairs = read(HERE/'results/paired.csv').set_index('segment')
    main = f[(f.venue == 'okx') & (f.year < 2026)].copy()
    rows = []
    dist = np.array([1.])
    for tag, g in main.groupby('segment'):
        prob = matched(g)
        rec = describe(tag, g, prob)
        np.testing.assert_allclose(rec['expectation'], pairs.at[tag, 'expected_hits'])
        dist = np.convolve(dist, prob)
        rows.append(rec)
    rows.append(describe('total', main, dist))
    main['changed'] = main.edge != main.track
    main['gained'] = main.changed & (main.track == main.eligible15)
    main['lost'] = main.changed & (main.edge == main.eligible15)
    states = main.groupby(['segment', 'state'])[['changed', 'gained', 'lost']].sum()
    np.testing.assert_array_equal(states.groupby(level=0).sum(),
        pairs.loc[sorted(main.segment.unique()), ['changed', 'gained', 'lost']])
    out.mkdir(parents=True, exist_ok=False)
    pd.DataFrame(rows).to_csv(out/'guard.csv', index=False)
    states.to_csv(out/'switches.csv')
    changes = main[main.changed][['segment','block','t','state','edge','track','eligible15','eligible89','reason']]
    changes.to_csv(out/'changes.csv', index=False)
    print(rows[-1])


if __name__ == '__main__':
    run(Path(sys.argv[1]))
