"""Post-primary follow-up, scoring disabled. Lock native Binance clocks and fixed votes."""
from tape_reclaim import HERE, Path, sys, np, pd, read, verify, markets
from issue_reclaim import paths
from venues import tape

YEARS = (2022, 2023, 2024, 2025)
RULES = ['hour', 'dual', 'a1', 'long', 'short']


def run(out):
    verify('DATA', 'FORECASTS')
    old = read(markets.HOLD/'forecasts/calls.csv')
    ok = read(HERE/'forecasts/calls.csv')
    nearby = np.sort(ok.t[(ok.venue == 'okx') & ok.year.isin(YEARS)].values)
    rows = []
    for y in YEARS:
        b, m, _, _, _ = tape('bn', y)
        g = old[(old.venue == 'bn') & (old.year == y)].rename(columns={'original': 'dual'})
        g = g[['venue', 'year', 'j', 't']+RULES].reset_index(drop=True)
        eq = np.testing.assert_array_equal
        eq(g.t, b.t.values[g.j])
        z = paths(b, m, 0, 1)[g.j]
        assert np.isfinite(z).all()
        single = z[:, 0]+z[:, 3] == 1
        outside = (z[:, 0]-z[:, 3]) == z[:, 12]
        g['held'] = np.where(single & outside, z[:, 12], 0).astype(int)
        g['away'] = (np.searchsorted(nearby, g.t+3600000, side='right') ==
                     np.searchsorted(nearby, g.t-3600000, side='left'))
        for rule in RULES:
            g['same_'+rule] = np.where(g.held == 0, 0, g[rule])
        rows.append(g)
        print(y, len(g), sum(g.held != 0), sum((g.held != 0) & (g.held != g.hour)), flush=True)
    df = pd.concat(rows, ignore_index=True)
    assert len(df) == 2903 and df.t.is_unique
    df.to_csv(out, index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
