"""Predeclared post-score check of prices after delivery, without filtering on future events."""
from forecast import (np, pd, START, D, H, STEP, MINUTE, GROUPS, Path, sys, HERE,
                      pin, read, market, GZIP)


def returns(k, y, data):
    b, m, valid, _ = market(k, y)
    f = data[(data.venue == k) & (data.year == y) & (data.old | data.lead.eq('sent'))].copy()
    f = f[['venue','year','t','j','old','lead','dual','signal']]
    f['lead'] = f.lead.eq('sent')
    f['week'] = (f.j-START)//(7*D)
    j = f.j.to_numpy()
    origin = (j+1)*5
    # The only broken full path in the union is from the earlier archive with zero volume.
    if not valid[j].all():
        assert y < 2024
        np.testing.assert_array_equal(valid[j],
            np.lib.stride_tricks.sliding_window_view(b.volume.values > 0, H+1)[j].all(axis=1))
    for h in [30, 45, 60]:
        ok = valid[j].copy()
        if y < 2024:
            ok = np.lib.stride_tricks.sliding_window_view(b.volume.values > 0, h//5+1)[j].all(axis=1)
        close = m[origin+h-1, 3].astype('int64')
        for d, lag in [(15, 1), (89, 2)]:
            start = m[origin+lag, 0].astype('int64')
            f[f'r{d}_{h}'] = np.where(ok, 10000.*(close-start)/start, np.nan)
    return f


def check_prices(b, m, part):
    # Alternate index by UTC timestamp plus the five-minute candle series.
    base = b.t.iat[0]-STEP
    bar = b.set_index('t')
    for r in part.itertuples():
        assert r.j == (r.t-base)//STEP-1 and r.week == (r.j//D-275)//7
        for delay in (15, 89):
            stamp = (r.t+delay*1000+MINUTE-1)//MINUTE*MINUTE
            entry = m[(stamp-base)//MINUTE, 0]/10000.
            for h in (30, 45, 60):
                value = getattr(r, f'r{delay}_{h}')
                endpoint = r.t+h*MINUTE
                if (b.volume.values[r.j:r.j+h//5+1] == 0).any():
                    assert np.isnan(value)
                else:
                    assert abs((bar.at[endpoint, 'close']/entry-1)*10000.-value) < 1e-8


def measure(f, delay, horizon, model, side):
    h = f[f[model] == side] if side else f
    key = f'r{delay}_{horizon}'
    delta = h[key]*h[model]
    right = int(sum(delta > 0))
    agree = sum(int((r.dual if model == 'dual' else r.signal)*getattr(r, key) > 0)
                for r in h.itertuples())
    assert agree == right
    return dict(delay=delay, horizon=horizon, model=model, side=side, sent=len(h), right=right,
                flat=sum(delta == 0), missing=sum(delta.isna()), rate=right/len(h) if len(h) else np.nan,
                mean_bp=delta.mean())


def compare(f, clock):
    y = f.r15_60
    was = y*f.dual > 0
    now = y*f.signal > 0
    swap = f.dual != f.signal
    gain = now & ~was
    loss = was & ~now
    unresolved = swap & (y.isna() | y.eq(0))
    assert sum(gain)+sum(loss)+sum(unresolved) == sum(swap)
    row = dict(clock=clock, sent=len(f), flips=sum(swap), gained=sum(gain), lost=sum(loss),
               unresolved=sum(unresolved), delta=(sum(gain)-sum(loss))/len(f))
    if f.year.nunique() == 4:
        gen = np.random.default_rng(2311)
        totals = np.zeros((10000, 2), dtype=int)
        for year, part in f.groupby('year'):
            v = np.zeros((52, 2), dtype=int)
            change = now.loc[part.index].astype(int)-was.loc[part.index].astype(int)
            np.add.at(v, part.week, np.column_stack((np.ones(len(part), dtype=int), change)))
            picks = gen.integers(52, size=(len(totals), 52))
            totals += v[picks].sum(1)
        assert (totals[:, 0] > 0).all()
        row['low'], row['high'] = np.quantile(totals[:, 1]/totals[:, 0], [.025, .975])
    return row


def run(out):
    pin('FORECASTS', 'RESULTS')
    q = read(HERE/'results/issues.csv.gz')
    all_rows, summaries, paired = [], [], []
    for k, y in GROUPS:
        part = returns(k, y, q)
        b, m, _, _ = market(k, y)
        check_prices(b, m, part)
        all_rows.append(part)
        print(k, y, len(part), 'UTC marks OK', flush=True)
    prices = pd.concat(all_rows, ignore_index=True)
    for k, group in prices.groupby('venue'):
        for y in (2022, 2023, 2024, 2025, 2026, 0):
            s = group[group.year == y] if y else group[group.year != 2026]
            for clock in ('old','lead'):
                f = s[s[clock]]
                paired.append(dict(venue=k, year=y, **compare(f, clock)))
                for d in (15, 89):
                    for h in (30, 45, 60):
                        for model in ('dual', 'signal'):
                            for sign in (0, 1, -1):
                                v = measure(f, d, h, model, sign)
                                summaries.append(dict(venue=k, year=y, clock=clock, **v))
    out.mkdir(parents=True, exist_ok=False)
    prices.to_csv(out/'prices.csv.gz', index=False, compression=GZIP)
    pd.DataFrame(summaries).to_csv(out/'directions.csv', index=False)
    pd.DataFrame(paired).to_csv(out/'switches.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
