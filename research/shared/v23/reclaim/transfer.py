"""Check fixed continuation at Binance clocks with separate scalar decision and payoff audits."""
from tape_reclaim import HERE, Path, sys, np, pd, read, verify
from continuation import YEARS, RULES
from venues import tape, earlier, gather
from audit_skew import validate_paths
from audit_grade import audit, legacy, sim
from audit_timing import eq
from grade import events, report


def check_signal(b, m, g, ok):
    for r in g.itertuples():
        assert r.t == b.t.iat[r.j]
        s = 5*(r.j-2)
        top = int(m[s-60:s, 1].max())
        bottom = int(m[s-60:s, 2].min())
        v = m[s:s+14]
        assert len(v) == 14
        up = all(p > top for p in v[-3:, 3]) and v[:, 2].min() >= bottom
        down = all(p < bottom for p in v[-3:, 3]) and v[:, 1].max() <= top
        assert r.held == int(up)-int(down)
        assert r.away == (np.min(abs(ok-r.t)) > 3600000)
        d = np.sign(b.close.iat[r.j]-b.close.iat[r.j-12])
        assert r.hour == (d or r.a1)
        for name in RULES:
            assert getattr(r, 'same_'+name) == (getattr(r, name) if r.held else 0)


def earlier_paths(b, m, g, legs, table):
    fees = read(earlier.HERE/'data/funding.csv')
    fees = fees[fees.venue == 'bn']
    assert (fees.time_ms-fees.stamp).abs().max() <= 1000
    closes = dict(zip(b.t, b.close))
    fund = {v.stamp: v.rate*closes[v.stamp] for v in fees.itertuples() if v.stamp in closes}
    values = b.values
    expected = []
    for r in legs.itertuples():
        assert r.t == b.t.iat[r.j]
        status, _, leg = legacy['audit_path'](values, r.j, r.side, r.t)
        assert r.status == status
        if leg:
            entry, _, close, reason = leg
            eq([entry, close], [r.entry, r.exit])
            assert reason == r.exit_kind
        else:
            assert np.isnan(r.entry) and np.isnan(r.exit) and r.exit_kind == 'none'
        expected.append(sim(values, r.j, r.t, r.side, fund))
    eq(legs[['fill', 'target', 'right60', 'net', 'funded', 'stress', 'stress_funded']].values.astype(float),
       expected)
    return audit(g, m, values, fund, table)


def run(out):
    verify('DATA', 'FORECASTS', 'TRANSFER')
    earlier.verify('RESULTS')
    gather.verify('RESULTS')
    ok = read(HERE/'forecasts/calls.csv')
    times = ok.t[(ok.venue == 'okx') & ok.year.isin(YEARS)].values
    calls = read(HERE/'extension_calls.csv')
    summaries, groups, frames = [], [], []
    for y in YEARS:
        b, m, valid, _, _ = tape('bn', y)
        q = calls[calls.year == y].reset_index(drop=True)
        check_signal(b, m, q, times)
        assert valid[q.j].all()
        g = events(q, m)
        keys = ['held']+['same_'+name for name in RULES]
        for key in keys:
            g['far_'+key] = g[key].where(g.away, 0)
        where = earlier.HERE if y < 2024 else gather.HERE
        ledger = read(where/'results/ledger.csv.gz')
        legs = ledger[(ledger.venue == 'bn') & (ledger.year == y)].reset_index(drop=True)
        assert set(zip(legs.t, legs.side)) == {(t, s) for t in g.t for s in (-1, 1)}
        assert len(legs) == len(g)*2
        table = pd.DataFrame([dict(year=y, **row) for key in keys+['far_'+k for k in keys]+RULES
                            for row in report(g.assign(select=1), legs, key) if row['scope'] == 'all'])
        count = (earlier_paths(b, m, g, legs, table) if y < 2024 else
                 validate_paths('bn', y, b, m, g, legs, table))
        for name, part in [('all', g), ('away', g[g.away])]:
            h = part[part.held != 0]
            delta = h[h.held != h.hour]
            groups.append(dict(year=y, scope=name, candidates=len(part), held=len(h),
                   eligible=sum(h.eligible15 != 0), disagreements=len(delta),
                   corrected=sum(delta.held == delta.eligible15), lost=sum(delta.hour == delta.eligible15),
                   held_hits=sum(h.held == h.eligible15), trend_hits=sum(h.hour == h.eligible15), paths=count))
        summaries.append(table)
        frames.append(g)
        print(y, 'verified', count, flush=True)
    out.mkdir(exist_ok=False, parents=True)
    pd.DataFrame(groups).to_csv(out/'paired.csv', index=False)
    pd.concat(summaries, ignore_index=True).to_csv(out/'summary.csv', index=False)
    pd.concat(frames, ignore_index=True).to_csv(out/'events.csv.gz', index=False,
                                              compression=dict(method='gzip', mtime=0))


if __name__ == '__main__':
    run(Path(sys.argv[1]))
