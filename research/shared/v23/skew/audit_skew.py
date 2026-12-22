"""No calls to predict or score. Check normal equations, scalars, pairs, paths and clocks."""
import json
from markets import (Path, sys, HERE, TIMING, D, H, STEP, np, pd, verify, read,
                     GROUPS, market, load, inputs)
from check_hold import recreate
from audit_flow import model_check
from audit_timing import (tree_prob, clocks, FIELDS, raw_row, scan, eq, audit_cost)
from audit_grade import legacy, sim, rates, audit

F = HERE/'forecasts'
R = HERE/'results'


def calendar_check(k, y, g, b, x):
    if y < 2024:
        a = json.loads((TIMING/'forecasts/weights'/f'{k}-{y}.json').read_text())
    else:
        a = load(y, k)[0]['A1']
    c = clocks(b, inputs(b))
    assert list(c) == a['features']
    rows = np.flatnonzero(np.isfinite(c.values).all(1) & (b.index >= 275*D)
                          & (b.index+H < len(b)))
    p, q = [tree_prob(a['heads'][str(s)], c.values[rows])/cut
            for s, cut in zip([1, -1], a['cuts'], strict=True)]
    expected, usage, last = [], {}, -100
    for i, u, v in zip(rows, p, q, strict=True):
        if max(u, v) < 1 or u == v or i-last < 6 or usage.get(i//D, 0) >= 3:
            continue
        usage[i//D] = usage.get(i//D, 0)+1
        last = i
        if y < 2024 or not any(d*D-H <= i < d*D for d in (365, 455)):
            expected.append([i, 1 if u > v else -1])
    eq(g[['j', 'a1']], expected)
    eq(g.t, b.t.values[g.j])
    eq(g.hour, np.where(x.ret12.values[g.j] == 0, g.a1, np.sign(x.ret12.values[g.j])))
    assert g.long.eq(1).all() and g.short.eq(-1).all() and g.dual.eq(g.original).all()
    for i in g.j:
        v = raw_row(b, b, i, 1)
        assert max(abs(v[n]-x.at[i, n]) for n in FIELDS) < 1.1e-6


def validate_fit(w, tr, truth, x, samples, flow):
    assert (len(tr), tr[0], tr[-1]) == (w['n'], w['first'], w['last'])
    up, dn = w['counts']
    prior = np.log(up*(len(tr)-dn)/(dn*(len(tr)-up)))
    eq(w['prior'], prior)
    scores = []
    for prefix, g in samples:
        j = g.j.values
        good = np.isfinite(x[j]).all(1)
        # No fallback on the six tested series or the crossed clocks.
        assert good.all()
        if flow:
            assert g[prefix+'flow_ok'].eq(True).all()
        res, side, p = model_check(tr, j, x, g.a1.values, truth, w)
        scores.append(res)
        if flow and not prefix:
            eq(p, g[['p_up', 'p_down']])
        diff = np.log(p[:, 0]*(1-p[:, 1])/(p[:, 1]*(1-p[:, 0])))
        base = 'raw' if flow else 'dual'
        keys = [base, 'raw_prior', 'raw_center'] if flow else [base, 'prior', 'center']
        eq(side, g[prefix+base])
        for key, shift in zip(keys, [0., prior, w['bias'][0]-w['bias'][1]], strict=True):
            eq(g[prefix+key+'_score'], diff-shift)
            eq(g[prefix+key], np.where(diff == shift, g.a1, np.sign(diff-shift)))
        if flow:
            continue
        active = tr[truth[tr] != 0]
        target = truth[active] == 1
        for key in ['natural', 'equal']:
            coef = np.array(w[key]['w'])
            def calculate(indices):
                z = np.clip((x[indices]-w['mean'])/w['scale'], -5, 5)
                return z, z@coef+w[key]['b']
            z, logodds = calculate(active)
            err = 1/(1+np.exp(-logodds))-target
            if key == 'equal':
                err[target] /= 2*target.mean()
                err[~target] /= 2*(~target).mean()
            residual = max(abs(err.mean()), np.max(abs(z.T@err+200*coef))/len(err))
            assert residual < 1e-6
            scores.append(residual)
            _, score = calculate(j)
            eq(g[prefix+key+'_score'], score)
            eq(g[prefix+key], np.where(score == 0, g.a1, np.sign(score)))
    return max(scores)


def models(k, y, g, mirror, b, ticks, valid, qty, x):
    idx = np.arange((g.block.max()-60)*D-H)
    p, q = (scan(ticks, idx, lag, 15)[0] for lag in (0, 1))
    truth = p*(p == q)
    a = x[FIELDS].values
    clean = valid[idx] & np.isfinite(a[idx]).all(1)
    if qty is not None:
        design = recreate(b, qty, x)
        ready = np.isfinite(design['raw'][idx]).all(1) & np.isfinite(design['slowraw'][idx]).all(1)
    for day, part in g.groupby('block'):
        m = json.loads((F/'weights'/f'{k}-{y}-{day}.json').read_text())
        tr = idx[clean & (idx >= (day-275)*D) & (idx+H < (day-60)*D)]
        assert m['day'] == day and m['price']['fields'] == FIELDS
        samples = [('', part)]
        if k == 'bn':
            samples.append(('bn_', mirror[mirror.block == day]))
        for _, sample in samples:
            eq(sample.t, b.t.values[sample.j])
            assert tr[-1]+H+60*D < day*D <= sample.j.min() <= sample.j.max() < (day+30)*D
        err = validate_fit(m['price'], tr, truth, a, samples, False)
        if qty is not None:
            err = max(err, validate_fit(m['flow'], tr[ready[tr]], truth, design['raw'], samples, True))
        yield dict(venue=k, year=y, block=day, first_alert=part.t.min(), last_label=b.t.iat[tr[-1]+H],
                   n=len(tr), max_residual=round(float(err), 11), models=6 if qty is not None else 4)


def verify_rank(g, blocks, metrics):
    assert len(metrics) == len(blocks.rule.unique())
    for r in metrics.itertuples():
        u, d = g.eligible15.eq(1), g.eligible15.eq(-1)
        pred = g[r.rule]
        eq([sum(u), sum(d), sum(pred == 1), sum(u & (pred == 1)), sum(d & (pred == -1))],
           [r.up, r.down, r.longs, r.hit_up, r.hit_down])
        eq(r.ba, (r.hit_up/r.up+r.hit_down/r.down)/2)
        now, late = pred.eq(g.eligible15), pred.eq(g.eligible89)
        eq([sum(now), sum(late), sum(now & ~late), sum(~now & late)],
           [r.hit15, r.hit89, r.lost89, r.new89])
        rows = blocks[blocks.rule == r.rule]
        assert len(rows) == g.block.nunique()
        for v in rows.itertuples():
            sub = g[g.block == v.block]
            score = sub.get(v.rule+'_score', sub[v.rule])
            a = score[sub.eligible15 == 1].values
            b = score[sub.eligible15 == -1].values
            diff = a[:, None]-b[None, :]
            rate = (sub[v.rule] == 1).mean()
            eq([v.wins, v.pairs, v.expected_up, v.expected_down, v.n, v.longs],
               [(diff > 0).sum()+.5*(diff == 0).sum(), diff.size, len(a)*rate, len(b)*(1-rate),
                len(sub), sum(sub[v.rule] == 1)])
        eq([r.auc, r.wins, r.pairs, r.expected_up, r.expected_down],
           [rows.wins.sum()/rows.pairs.sum(), rows.wins.sum(), rows.pairs.sum(),
            rows.expected_up.sum(), rows.expected_down.sum()])


def interval(g, row):
    n = 13 if row.year == 2026 else 52
    table = np.zeros((n, 6))
    for r in g.itertuples():
        if r.eligible15:
            j = (r.j-275*D)//(7*D)
            i = 0 if r.eligible15 == 1 else 3
            table[j, i:i+3] += [1, r.dual == r.eligible15, r.equal == r.eligible15]
    u, a, b, d, e, f = table.sum(0)
    eq([row.dual_ba, row.equal_ba, row.delta], [(a/u+e/d)/2, (b/u+f/d)/2, ((b-a)/u+(f-e)/d)/2])
    for s, name in [(1, 'up'), (-1, 'down')]:
        y = g[g.eligible15 == s]
        assert len(y) == row[name]
        assert sum((y.dual != s) & (y.equal == s)) == row[name+'_gain']
        assert sum((y.dual == s) & (y.equal != s)) == row[name+'_loss']
    draws = np.random.default_rng(2307).integers(0, n, (10000, n))
    times = np.zeros_like(draws)
    for col in draws.T:
        times[np.arange(len(col)), col] += 1
    u, a, b, d, e, f = (times@table).T
    ok = u*d > 0
    assert row.discarded == sum(~ok)
    delta = .5*((b-a)[ok]/u[ok]+(f-e)[ok]/d[ok])
    tail = 2.5 if n == 13 else .625
    eq([row.low, row.high], np.percentile(delta, [tail, 100-tail]))


def validate_paths(k, y, b, ticks, g, legs, summary):
    if y < 2024:
        fund = audit_cost(b, g, k, legs)
    else:
        fund = rates(k, b)
        actual = []
        for r in legs.itertuples():
            assert r.t == b.t.iat[r.j]
            status, _, leg = legacy['audit_path'](b.values, r.j, r.side, r.t)
            assert r.status == status
            if leg:
                entry, _, exit_price, reason = leg
                eq([r.entry, r.exit], [entry, exit_price])
                assert reason == r.exit_kind
            else:
                assert np.isnan(r.entry) and np.isnan(r.exit) and r.exit_kind == 'none'
            actual.append(sim(b.values, r.j, r.t, r.side, fund))
        fields = ['fill', 'target', 'right60', 'net', 'funded', 'stress', 'stress_funded']
        eq(legs[fields].values.astype(float), actual)
    assert len(legs) == len(g)*2 and not legs.duplicated(['j', 'side']).any()
    eq(summary.rate, summary.hit/summary.n)
    eq(summary.conditional, summary.hit/summary.eligible)
    return audit(g, ticks, b.values, fund, summary)


def run(out):
    verify('FORECASTS', 'RESULTS')
    calls = read(F/'calls.csv')
    alerts = read(R/'alerts.csv.gz')
    pd.testing.assert_frame_equal(calls, alerts[calls.columns])
    mirror = alerts[(alerts.venue == 'okx') & (alerts.year == 2026)]
    paths, trained = [], []
    for k, y in GROUPS:
        def take(df):
            return df[(df.venue == k) & (df.year == y)].reset_index(drop=True)
        g = take(alerts)
        b, ticks, valid, qty, x = market(k, y)
        assert valid[g.j].all()
        calendar_check(k, y, g, b, x)
        trained.extend(models(k, y, g, mirror, b, ticks, valid, qty, x))
        interval(g, take(read(R/'paired.csv')).iloc[0])
        metrics = take(read(R/'metrics.csv'))
        verify_rank(g, take(read(R/'blocks.csv')), metrics)
        summary = take(read(R/'summary.csv'))
        count = validate_paths(k, y, b, ticks, g, take(read(R/'ledger.csv.gz')), summary)
        eq(metrics[['per_alert', 'funded']], summary[summary.side == 0][['per_alert', 'funded']])
        paths.append(dict(venue=k, year=y, clocks=len(g), paths=count, summaries=len(summary)))
        print(paths[-1], flush=True)
    assert len(trained) == 54 and len(calls) == 3184
    out.mkdir(exist_ok=False, parents=True)
    pd.DataFrame(paths).to_csv(out/'paths.csv', index=False)
    pd.DataFrame(trained).to_csv(out/'fits.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
