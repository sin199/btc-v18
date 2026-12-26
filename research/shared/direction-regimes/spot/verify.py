"""Complete alternate RG05 audit. Run from research/shared/direction-regimes."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import pandas as pd

from spot.verify_raw import (HERE, ROOT, CUT, START, M, TEST, cash_reference, find_waves,
                             minute_inputs, second_paths, verify_paths)
from spot.verify_fit import fit_checks
from spot.verify_score import bootstrap, verify_clock


def run(month_archive, spot_archive, tape, out):
    if not __debug__:
        raise RuntimeError('checks require a normal Python interpreter')
    for key in ['PLAN', 'SOURCE', 'ARCHIVES', 'TRAIN', 'LOCK', 'SCORE', 'RESULT']:
        for record in (HERE/(key+'.sha256')).read_text().splitlines():
            digest, file = record.split()
            assert sha256((HERE/file).read_bytes()).hexdigest() == digest, file
    c = pd.read_csv(ROOT/'locked/calls.csv.gz')
    fixed = c[(c.t >= START) & (c.G_act == 1)].set_index('t')
    train = (c.common == 1) & (c.G != 0) & (c.t >= START) & (c.t + 36*M <= CUT)
    test = (c.t >= TEST) & (c.G_act == 1)
    subset = c[train | test].set_index('t')[['G', 'G_act']]
    assert len(fixed) == 980 and len(subset) == 8228
    seconds = second_paths(tape, fixed.index)
    bars, fee, stream, targets = minute_inputs(month_archive, subset)
    waves = find_waves(bars)
    quotes, prior = verify_paths(seconds, fixed.index.to_numpy(), bars, fee)
    print('reconciled quote windows', len(quotes), flush=True)
    cash = cash_reference(spot_archive, fixed.index)
    pred, err = fit_checks(fixed, subset, seconds, prior, cash, stream, targets, quotes)
    print('all refits agree on directions', len(pred)*len(err), flush=True)
    monthly, stats = verify_clock(pred, quotes, waves)
    stats.update(spot_windows=len(cash), spot_seconds=len(cash)*90, agg_prints=int(seconds[:, :, 7].sum()),
                 futures_minute_grid=len(bars), wave_count=len(waves), quote_pairs=len(quotes),
                 fitted_directions=len(pred)*len(err), changed_directions=0,
                 max_absolute_coefficient_error=err, interval_checks=bootstrap(monthly))
    with out.open('x') as f:
        json.dump(stats, f, indent=2, sort_keys=True)
        f.write('\n')
    print(stats)


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
