"""Verify gates, causal timing, two fitted heads and simulated costs via earlier audit paths."""
from collections import Counter
from clocks_wave import (HERE, Path, sys, np, pd, GROUPS, D, STEP, H, START,
                         pinned, market, tree, weights, clocks, read)
from audit_timing import eq, scan, tree_prob, audit_cost, FIELDS
from audit_flow import model_check
from audit_grade import rates, sim, legacy


def gates(raw, b, x, k, y):
    h = tree(k, y)
    z = clocks(b, x)[h['features']].to_numpy()
    ids = np.arange(START, len(b)-H)
    ids = ids[np.isfinite(z[ids]).all(axis=1)]
    p, q = [tree_prob(h['heads'][str(s)], z[ids])/v for s, v in zip([1, -1], h['cuts'], strict=True)]
    keep = ((p > q) & (p >= 1)) | ((q > p) & (q >= 1))
    j = ids[keep]
    eq(j, raw.j)
    eq(b.t.values[j], raw.t)
    eq(np.sign(p[keep]-q[keep]), raw.a1)
    move = np.sign(x.ret12.values[j])
    eq(np.where(move, move, raw.a1), raw.hour)
    for key in ['old', 'pace', 'gap']:
        count = Counter()
        accepted = []
        for i, actual in zip(j, raw[key], strict=True):
            day = i//D
            bar = i%D
            slot = 1 + int(bar >= 96) + int(bar >= 192)
            if accepted and i-accepted[-1] < 6:
                state = 'cooldown'
            elif key != 'gap' and count[day] == 3:
                state = 'daily'
            elif key == 'pace' and count[day] >= slot:
                state = 'reserve'
            else:
                accepted.append(i)
                count[day] += 1
                state = 'sent'
            if y in [2024, 2025] and day in [364, 454] and bar >= D-H:
                state = 'boundary'
            assert state == actual, (i, key, state, actual)


def verify_models(k, y, x, raw, m, valid):
    z = x[FIELDS].values
    days = range(275, len(x)//D, 30)
    idx = np.arange((days[-1]-60)*D-H)
    a, b = [scan(m, idx, lag, 15)[0] for lag in (0, 1)]
    labels = np.where(a == b, a, 0)
    ok = valid[idx] & np.isfinite(z[idx]).all(1)
    for day in days:
        part = raw[raw.j.between(day*D, (day+30)*D-1)]
        assert len(part) and part.block.eq(day).all()
        tr = idx[ok & (idx >= (day-275)*D) & (idx+H < (day-60)*D)]
        assert tr[-1]+H+60*D < day*D <= part.j.min()
        residual, pred, _ = model_check(tr, part.j.values, z, part.a1.values, labels, weights(k, y, day))
        eq(pred, part.dual)
        yield dict(venue=k, year=y, day=day, fitted=len(tr), last=tr[-1], first_call=part.j.min(),
                   scored=len(part), max_gradient=residual)


def charges(b, k, y, f, legs):
    assert len(f)*2 == len(legs)
    assert {(i, s) for i in f.j for s in [1, -1]} == set(zip(legs.j, legs.side))
    if y < 2024:
        audit_cost(b, f, k, legs)
        return
    fund = rates(k, b)
    expected = []
    v = b.values
    for r in legs.itertuples():
        assert b.t.iat[r.j] == r.t
        state, _, path = legacy['audit_path'](v, r.j, r.side, r.t)
        assert state == r.status
        if path:
            entry, end, price, why = path
            eq([entry, price], [r.entry, r.exit])
            assert why == r.exit_kind
        else:
            assert np.isnan(r.entry) and np.isnan(r.exit) and r.exit_kind == 'none'
        expected.append(sim(v, r.j, r.t, r.side, fund))
    eq(legs[['fill','target','right60','net','funded','stress','stress_funded']].values.astype(float), expected)


def run(out):
    pinned('CALLS', 'RESULTS', 'MATCHED')
    fits, checks = [], []
    data = [read(HERE/file) for file in ('calls.csv.gz', 'results/issues.csv.gz', 'results/legs.csv.gz')]
    for k, y in GROUPS:
        b, m, valid, x = market(k, y)
        raw, f, legs = [g[(g.venue == k) & (g.year == y)].reset_index(drop=True) for g in data]
        gates(raw, b, x, k, y)
        fits.extend(verify_models(k, y, x, raw, m, valid))
        accepted = raw[raw.old.eq('sent') | raw.pace.eq('sent') | raw.gap.eq('sent')]
        pd.testing.assert_frame_equal(f[raw.columns], accepted.reset_index(drop=True))
        assert valid[f.j].all() and f.complete.all()
        charges(b, k, y, f, legs)
        checks.append(dict(venue=k, year=y, candidates=len(raw), distinct_calls=len(f),
                           legs=len(legs), fills=legs['fill'].sum()))
        print(k, y, 'gates, heads, charges OK', flush=True)
    out.mkdir(parents=True, exist_ok=False)
    pd.DataFrame(fits).to_csv(out/'fits.csv', index=False)
    pd.DataFrame(checks).to_csv(out/'clock.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
