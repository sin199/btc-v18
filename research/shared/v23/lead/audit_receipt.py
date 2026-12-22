"""Independent row counters and block multiplicities for the fixed-horizon diagnostic."""
from collections import defaultdict, Counter
from forecast import sys, Path, HERE, pin, read, np, pd
from audit_timing import eq


def run(out):
    pin('FORECASTS', 'RESULTS', 'RECEIPT')
    p = read(HERE/'receipt/prices.csv.gz')
    q = read(HERE/'results/issues.csv.gz')
    base = q[q.old | (q.lead == 'sent')]
    cols = ['venue','year','j','t','dual','signal','old']
    pd.testing.assert_frame_equal(base[cols].reset_index(drop=True), p[cols])
    np.testing.assert_array_equal(base.lead == 'sent', p.lead)
    sums = defaultdict(lambda: np.zeros(5))
    swaps = defaultdict(Counter)
    blocks = defaultdict(lambda: np.zeros((4, 52, 2), dtype=int))
    for a in p.itertuples():
        years = [a.year, 0] if a.year < 2026 else [a.year]
        for clock in ['old', 'lead']:
            if not getattr(a, clock):
                continue
            for yr in years:
                key = (a.venue, yr, clock)
                c = swaps[key]
                c['n'] += 1
                gain = int(a.signal*a.r15_60 > 0)-int(a.dual*a.r15_60 > 0)
                c['flip'] += int(a.signal != a.dual)
                c['gained'] += int(gain > 0)
                c['lost'] += int(gain < 0)
                if yr == 0:
                    blocks[key][a.year-2022, a.week] += [1, gain]
                for d in (15,89):
                    for h in (30,45,60):
                        r = getattr(a, f'r{d}_{h}')
                        for name, sign in [('dual',a.dual), ('signal',a.signal)]:
                            for side in [0, sign]:
                                sums[key+(d,h,name,side)] += [1, int(r*sign > 0), int(r == 0),
                                    int(pd.isna(r)), r*sign if pd.notna(r) else 0.]
    rows = read(HERE/'receipt/directions.csv')
    keys = list(rows.columns[:7])
    assert len(rows) == 2*6*2*2*3*2*3 and not rows.duplicated(keys).any()
    for r in rows.itertuples(index=False):
        n, right, flat, na, total = sums[tuple(r[:7])]
        eq([n, right, flat, na, right/n if n else np.nan, total/(n-na) if n > na else np.nan],
           [r.sent, r.right, r.flat, r.missing, r.rate, r.mean_bp])
    tests = read(HERE/'receipt/switches.csv')
    assert len(tests) == 24 and not tests.duplicated(keys[:3]).any()
    checks = []
    for r in tests.itertuples():
        key = r.venue, r.year, r.clock
        c = swaps[key]
        eq([r.sent,r.flips,r.gained,r.lost,r.unresolved,r.delta],
           [c['n'],c['flip'],c['gained'],c['lost'],c['flip']-c['gained']-c['lost'],
            (c['gained']-c['lost'])/c['n']])
        if r.year:
            continue
        rng = np.random.default_rng(2311)
        aggregate = np.zeros((10000, 2), dtype=int)
        for segment in blocks[key]:
            freq = np.zeros((10000, 52), dtype=int)
            for col in rng.integers(0, 52, size=freq.shape).T:
                freq[np.arange(len(col)), col] += 1
            aggregate += freq@segment
        n, delta = aggregate.T
        eq(np.percentile(delta/n, [2.5, 97.5]), [r.low, r.high])
        checks.append(dict(venue=r.venue, clock=r.clock, alerts=c['n'], changes=c['flip'],
                           net_correct=c['gained']-c['lost'], draws=len(delta)))
    pd.DataFrame(checks).to_csv(out, index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
