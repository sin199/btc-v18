"""Descriptive attribution after primary scoring. Each usable wave belongs to one stage."""
from collections import Counter
from clocks_wave import HERE, GROUPS, pd, Path, sys, pinned, read

STAGES = ('no_candidate', 'not_early', 'failed_price', 'daily_only', 'cooldown_only',
          'boundary_only', 'mixed', 'wrong', 'hit')


def funnel(g, w, raw, delay):
    d = str(delay)
    status = dict(zip(raw.j, raw.old))
    joined = w[w.j.isin(status)].copy()
    joined['state'] = joined.j.map(status)
    flags = joined.groupby('wave')['t'].min().to_dict()
    ok = joined[joined['valid'+d]].groupby('wave').state.agg(set).to_dict()
    keys = {1: Counter(), -1: Counter()}
    for a in g[g['usable'+d]].itertuples():
        ids = ok.get(a.wave, set())
        assert bool(ids) == getattr(a, 'raw_ok'+d)
        state = getattr(a, 'old'+d)
        if 'sent' in ids:
            assert state in ('hit', 'wrong')
            code = state
        elif ids:
            code = next(iter(ids))+'_only' if len(ids) == 1 else 'mixed'
        elif a.wave not in flags:
            assert state == 'no_raw'
            code = 'no_candidate'
        elif flags[a.wave]+600000+delay*1000 > a.onset:
            code = 'not_early'
        else:
            code = 'failed_price'
        assert code in STAGES
        keys[a.side][code] += 1
    for side, counts in [(1, keys[1]), (-1, keys[-1]), (0, keys[1]+keys[-1])]:
        yield dict(side=side, usable=sum(counts.values()), **{key: counts[key] for key in STAGES})


def run(path):
    pinned('CALLS', 'RESULTS', 'MATCHED')
    tables = [read(HERE/file) for file in ('results/waves.csv.gz', 'results/members.csv.gz', 'calls.csv.gz')]
    rows = []
    for k, y in GROUPS:
        parts = [a[(a.venue == k) & (a.year == y)] for a in tables]
        for delay in (15, 89):
            for row in funnel(*parts, delay):
                rows.append(dict(venue=k, year=y, delay=delay, **row))
    df = pd.DataFrame(rows)
    agg = df[df.year < 2026].groupby(['venue', 'delay', 'side'], as_index=False)[['usable', *STAGES]].sum()
    pd.concat([df, agg.assign(year=0)], ignore_index=True).to_csv(path, index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
