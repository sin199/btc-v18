"""Independent left-to-right reconstruction. Neither new model nor scoring module is imported."""
import json
from tape_reclaim import (HERE, NEW, SERIES, D, H, SCALE, STEP, SLOT, Path, sys,
                          np, pd, gather, read, market, prefix, verify)
from audit_flow import model_check, tree_prob, schedule, clocks, FIELDS, raw_row
from audit_timing import eq, scan
from audit_skew import calendar_check, validate_paths
from audit_grade import audit, legacy, sim

F = HERE/'forecasts'
R = HERE/'results'
FIELDS_1M = ['high_cross', 'high_extent', 'high_end', 'low_cross', 'low_extent', 'low_end',
             'high_age', 'high_accepted', 'high_back', 'low_age', 'low_accepted', 'low_back']


def reconstruct(b, m, lag, offset):
    i = np.arange(14, len(b))
    older = np.arange(3, 15)
    h = np.rint(b.high.values[i[:, None]-older].max(1)*SCALE)
    l = np.rint(b.low.values[i[:, None]-older].min(1)*SCALE)
    span = np.maximum(h-l, np.rint(b.close.values[i-3]*SCALE)*.0001)
    out = np.full((len(b), 13), np.nan)
    z = np.zeros((len(i), 13))
    for col, level, d, ix in [(1, h, 1, 0), (2, l, -1, 3)]:
        last = np.zeros(len(i), int)
        count = np.zeros(len(i), int)
        size = 15-lag
        for j in range(size):
            p = 5*(i-2)+j
            distance = d*(m[p, col]-level)
            close = d*(m[p, 3]-level)
            first = (distance > 0) & (z[:, ix] == 0)
            z[first, ix+6] = 1-j/size
            z[first, ix] = 1
            z[:, ix+1] = np.maximum(z[:, ix+1], distance/span)
            z[:, ix+2] = z[:, ix]*close/span
            count += close > 0
            last = ((2*last) + (close > 0)) % 8
        z[:, ix+7] = count/size
        z[:, ix+8] = (count > 0) & (last == 0)
        z[(last == 0) & (z[:, ix] == 1), 12] = -d
        z[last == 7, 12] = d
    z[(z[:, 0]+z[:, 3]) == 2, -1] = 0
    out[i] = z
    out[b.volume.rolling(15).min().fillna(0).eq(0)] = np.nan
    return out[offset:]


def clocks_check(tag, g, b, valid, x):
    k, y = g.venue.iat[0], g.year.iat[0]
    if k == 'okx' or y == 2026:
        calendar_check(k, y, g, b, x)
    elif tag != NEW:
        schedule(k, y, b, x, valid, g)
        eq(g.dual, g.original)
    else:
        tree = json.loads((F/'oct-tree.json').read_text())
        c = clocks(b, x)
        assert list(c) == tree['features']
        t = np.flatnonzero(np.isfinite(c.values).all(1) & (b.index >= 215*D)
                           & (b.index+12 < len(b)))
        p = np.column_stack([tree_prob(tree['heads'][s], c.values[t]) for s in ('1', '-1')])
        cuts = np.percentile(p[t+H < 275*D], 98, axis=0)
        eq(cuts, tree['cuts'])
        prev, used, expected = -6, {}, []
        for j, (a, d) in zip(t, p/cuts, strict=True):
            if j < 275*D or max(a, d) < 1 or a == d or j-prev < 6 or used.get(j//D, 0) == 3:
                continue
            used[j//D] = used.get(j//D, 0)+1
            prev = j
            expected.append([j, 1 if a > d else -1])
        eq(g[['j', 'a1']], expected)
        for j in g.j:
            item = raw_row(b, b, j, 1)
            assert max(abs(item[key]-x.at[j, key]) for key in FIELDS) <= 1.1e-6
    eq(b.t.values[g.j], g.t)
    eq(g.hour, np.where(x.ret12.values[g.j] == 0, g.a1, np.sign(x.ret12.values[g.j])))
    assert g.long.eq(1).all() and g.short.eq(-1).all()


def training(tag, g, b, m, valid, x):
    hist, minutes, skip = prefix(tag, b, m)
    arrays = {'dual': x[FIELDS].values}
    for lag, suf in [(1, ''), (2, '2')]:
        z = reconstruct(hist, minutes, lag, skip)
        eq(g[[k+suf for k in FIELDS_1M]], z[g.j, :12])
        assert g['ready'+suf].all()
        crossed = (z[g.j, 0]+z[g.j, 3]) > 0
        eq(g['cross'+suf], crossed)
        vote = z[g.j, 12]
        eq(g['read'+suf], vote)
        eq(g['simple'+suf], np.where(vote != 0, vote, g.dual))
        eq(g['guard'+suf], np.where(crossed & (vote != g['track'+suf]), 0, g['track'+suf]))
        arrays['edge'+suf] = np.column_stack([arrays['dual'], z[:, :6]])
        arrays['track'+suf] = np.column_stack([arrays['dual'], z[:, :12]])
    ids = np.arange((max(g.block)-60)*D-H)
    p, q = [scan(m, ids, lag, 15)[0] for lag in (0, 1)]
    y = np.where(p == q, p, 0)
    ok = valid[ids].copy()
    for values in arrays.values():
        ok &= np.isfinite(values[ids]).all(1)
    for day, group in g.groupby('block'):
        model = json.loads((F/'weights'/f'{tag}-{day}.json').read_text())
        assert model['columns'] == FIELDS+FIELDS_1M
        tr = ids[ok & (ids >= (day-275)*D) & (ids+H < (day-60)*D)]
        te = group.j.to_numpy()
        assert [tr[0], tr[-1], len(tr)] == [model['first'], model['last'], model['n']]
        assert tr[-1]+H+60*D < day*D <= te.min() <= te.max() < (day+30)*D
        errors = []
        for name, values in arrays.items():
            res, side, prob = model_check(tr, te, values, group.a1.values, y, model[name])
            mask = np.ones(len(te), bool) if name == 'dual' else group['cross2' if name.endswith('2') else 'cross']
            eq(group[name], np.where(mask, side, group.dual))
            eq(group[name+'_margin'], np.where(mask, prob[:, 0]-prob[:, 1], np.nan))
            errors.append(res)
        yield dict(segment=tag, block=day, n=len(tr), cutoff=b.t.iat[tr[-1]+H],
                   first=group.t.min(), max_residual=round(float(max(errors)), 11))


def ledger_check(tag, g, b, m, legs, summary):
    k, y = g.venue.iat[0], g.year.iat[0]
    if k == 'okx' or y == 2026:
        return validate_paths(k, y, b, m, g, legs, summary)
    f = read(HERE/'data/rates.csv' if tag == NEW else gather.DATA/'funding.csv')
    eq(np.diff(f.stamp), SLOT)
    assert (f.stamp-f.time_ms).abs().max() <= 1000
    by_time = dict(zip(b.t, b.close))
    fund = {r.stamp: by_time[r.stamp]*r.rate for r in f.itertuples() if r.stamp in by_time}
    vals = b.to_numpy()
    assert len(legs) == 2*len(g) and not legs.duplicated(['j', 'side']).any()
    compare = []
    for r in legs.itertuples():
        assert b.t.iat[r.j] == r.t
        status, _, trade = legacy['audit_path'](vals, r.j, r.side, r.t)
        assert status == r.status
        if trade:
            entry, _, close, why = trade
            eq([entry, close], [r.entry, r.exit])
            assert why == r.exit_kind
        else:
            assert np.isnan(r.entry) and np.isnan(r.exit) and r.exit_kind == 'none'
        compare.append(sim(vals, r.j, r.t, r.side, fund))
    cols = ['fill', 'target', 'right60', 'net', 'funded', 'stress', 'stress_funded']
    eq(legs[cols].values.astype(float), compare)
    return audit(g, m, vals, fund, summary)


def pairs(g, days, rec):
    n = (days+6)//7
    weekly = np.zeros((n, 3))
    groups = {}
    caveats = ['quiet', 'early', 'ambiguous', 'no_close', 'opposite', 'repriced']
    for r in g.itertuples():
        w = (r.j-275*D)//(7*D)
        correct = r.track == r.eligible15
        if r.cross:
            weekly[w] += [1, int(correct), int(r.edge == r.eligible15)]
        cell = groups.setdefault((w, r.track, r.cross), [0, 0, 0])
        cell[0] += 1
        cell[1] += int(r.guard != 0)
        cell[2] += int(correct)
        if not r.eligible15:
            flags = [r.first25 < 0, r.first25*60 < 615, not r.touch, not r.close_side,
                     r.close_side != r.touch, True]
            assert r.reason == caveats[flags.index(True)]
        else:
            assert r.reason == 'eligible'
    expected = sum(kept*hits/size for size, kept, hits in groups.values())
    eq(rec.expected_hits, expected)
    eq([rec.retained, rec.kept_hits, rec.silent_hit],
       [sum(g.guard != 0), sum((g.guard != 0) & (g.guard == g.eligible15)),
        sum((g.guard == 0) & (g.track == g.eligible15))])
    total, new, old = weekly.sum(0)
    eq([rec.crossed, rec.track, rec.edge, rec.delta], [total, new, old, (new-old)/total])
    hit = g.track == g.eligible15
    base = g.edge == g.eligible15
    expected = [sum(g.track != g.edge), sum(hit & ~base), sum(base & ~hit),
                sum((hit & (g.track == 1)))-sum((base & (g.edge == 1))),
                sum((hit & (g.track == -1)))-sum((base & (g.edge == -1))),
                sum(g.track == g.eligible89)-sum(g.edge == g.eligible89),
                sum(g.track2 == g.eligible15)-sum(g.edge2 == g.eligible15)]
    eq([rec.changed, rec.gained, rec.lost, rec.up_change, rec.down_change,
        rec.change89, rec.lag2_change], expected)
    assert rec.eligible == sum(g.cross & g.eligible15.ne(0))
    dist = np.random.default_rng(2308).integers(0, n, size=(10000, n))
    weights = np.zeros_like(dist)
    for col in dist.T:
        weights[np.arange(len(col)), col] += 1
    num, a, b = (weights@weekly).T
    ok = num > 0
    assert rec.discarded == sum(~ok)
    tail = .625 if days == 360 else 2.5
    eq([rec.low, rec.high], np.percentile(((a-b)[ok]/num[ok]), [tail, 100-tail]))


def run(out):
    verify('DATA', 'FORECASTS', 'RESULTS')
    df = read(R/'alerts.csv.gz')
    calls = read(F/'calls.csv')
    pd.testing.assert_frame_equal(calls, df[calls.columns])
    assert len(df) == 4100 and not df.duplicated(['venue', 't']).any()
    fits, checks = [], []
    for tag, days in SERIES.items():
        def take(table):
            return table[table.segment == tag].reset_index(drop=True)
        g = take(df)
        b, m, v, x = market(tag)
        assert v[g.j].all()
        clocks_check(tag, g, b, v, x)
        fits.extend(training(tag, g, b, m, v, x))
        pairs(g, days, take(read(R/'paired.csv')).iloc[0])
        legs = take(read(R/'ledger.csv.gz'))
        summary = take(read(R/'summary.csv'))
        count = ledger_check(tag, g, b, m, legs, summary)
        eq(summary.per_clock, (summary.per_alert*summary.n).fillna(0)/len(g))
        eq(summary.rate, summary.hit/summary.n)
        eq(summary.conditional, summary.hit/summary.eligible)
        for r in summary.itertuples():
            given = g[g[r.rule] == r.side] if r.side else g[g[r.rule] != 0]
            for k in ['quiet', 'early', 'ambiguous', 'no_close', 'opposite', 'repriced']:
                assert getattr(r, k) == sum(given.reason == k)
        checks.append(dict(segment=tag, alerts=len(g), paths=count, summaries=len(summary)))
        print(checks[-1], flush=True)
    assert len(fits) == 77
    out.mkdir(parents=True, exist_ok=False)
    pd.DataFrame(fits).to_csv(out/'fits.csv', index=False)
    pd.DataFrame(checks).to_csv(out/'paths.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
