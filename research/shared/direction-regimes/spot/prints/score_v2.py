"""Public raw trade audit and attribution for every G decision. Requires a prior lock."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from spot.source import HERE, ROOT, TEST, require
from spot.judgment import predictions, WAVES, read_pinned
from spot.prints.quote import verify_lock
from spot.prints.settlement_v2 import calculate
from spot.prints.effects import breakdown, revisions, limits, resample, MAIN

PACK = {'method': 'gzip', 'compresslevel': 7, 'mtime': 0}
COMPRESSED = ('ledger', 'quote', 'compare_seconds', 'compare_quotes')


def archive_changes(f, scored, shift):
    both = []
    raw = shift[shift.t >= TEST]
    for d in [120, 150, 300, 330]:
        p = raw.loc[raw.lag == d]
        require(np.array_equal(p.t, f.t), 'receipt dates')
        for k in ['G', 'U', 'P', 'X', 'X_keep', 'A', 'B', 'B_keep', 'B_valid']:
            s, use, now, sides = scored[k, d]
            old = (p.before.values*s > 0) & use
            active = now['right'] & use
            signed = sides['right'] & use
            require(np.array_equal(active, use & (p.after.values*s > 0)), 'unexpected direction')
            both.append(dict(model=k, lag=d, n=use.sum(), aggregated=old.sum(), raw=active.sum(),
                             gained=(active & ~old).sum(), lost=(old & ~active).sum(), matched=signed.sum(),
                             gained_side=(signed & ~active).sum(), lost_side=(active & ~signed).sum()))
    return pd.DataFrame(both)


def run(cache, manifest, locked, agg, spot, minute, out):
    verify_lock(locked)
    extra = pd.read_csv(locked/'decisions.csv')
    fixed = predictions(HERE/'locked')
    require(fixed.t.equals(extra.t) and fixed.G.equals(extra.G), 'clock or score changed')
    f = fixed.merge(extra, on=['t', 'G'], how='inner', validate='1:1')
    inputs = pd.read_csv(locked/'inputs.csv')
    waves = read_pinned(ROOT/'observed/primary_waves.csv.gz', WAVES)
    waves = waves[waves.touch >= TEST].reset_index(drop=True)
    data = calculate(cache, manifest, inputs, agg, spot, minute)
    scored, records = breakdown(f, data['quote'], waves)
    data.update(records)
    data['flips'], data['rejected'] = revisions(scored)
    data['intervals'], data['stability'] = resample(data['monthly'])
    data['boundary'] = limits(scored)
    data['sources'] = archive_changes(f, scored, data['compare_quotes'])
    out.mkdir()
    for key, frame in data.items():
        ext = '.csv.gz' if key in COMPRESSED else '.csv'
        frame.to_csv(out/(key+ext), index=False, mode='x', float_format='%.14g',
                     compression=PACK if key in COMPRESSED else None)
    raw = data['summary']
    print(raw[(raw.side == 'all') & (raw.lag == MAIN[0])][
        ['model', 'lag', 'n', 'abstain', 'right', 'rate', 'dual', 'early', 'net_bp']].to_string(index=False))
    print(data['intervals'].query('primary == 1').to_string(index=False))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
