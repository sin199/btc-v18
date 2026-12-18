"""Offline comparison. Supply a pinned history/v15-v17 checkout after versions/verify.sh."""
import argparse
import os
from pathlib import Path
import tempfile

for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[key] = '1'

import numpy as np
import pandas as pd

from signals import HERE, START, STOP, check_inputs, decisions
from features import load
from measure import compare, review, trend


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('history', type=Path)
    parser.add_argument('--output', type=Path, default=HERE / 'results')
    args = parser.parse_args()
    root = args.history.resolve()
    check_inputs(root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    names = ('summary', 'alerts', 'events', 'periods', 'stress', 'review', 'kronos',
             'trend', 'trend_stats', 'moves24h', 'overlap', 'causes', 'alignment',
             'tests', 'decisions', 'refit', 'splits', 'opportunities', 'stability')
    tables = {name: [] for name in names}
    for venue in ('bn', 'okx'):
        print(f'{venue}: archived signals and rolling refit', flush=True)
        bars = load(venue)
        splits = []
        with tempfile.TemporaryDirectory(dir=args.output.parent) as scratch:
            streams, states, replay, refit, ready = decisions(venue, bars, root, Path(scratch), splits)
        tables['splits'].append(pd.DataFrame(splits).assign(venue=venue))
        tables['refit'].append(refit.assign(venue=venue))
        grid = pd.DataFrame({name: values[START:STOP] for name, values in {**streams, **states}.items()})
        tables['decisions'].append(grid.assign(i=np.arange(START, STOP), venue=venue, v18_ready=ready[START:STOP]))
        review(venue, bars, replay, root, tables)
        if venue == 'bn':
            trend(bars, root, tables)
        compare(venue, streams, bars, states, ready, tables)

    args.output.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        result = pd.DataFrame(rows) if isinstance(rows[0], dict) else pd.concat(rows, ignore_index=True)
        zipped = name in ('alerts', 'events', 'decisions')
        filename = name + ('.csv.gz' if zipped else '.csv')
        compression = {'method': 'gzip', 'mtime': 0} if zipped else None
        result.to_csv(args.output / filename, index=False, float_format='%.14g',
                      lineterminator='\n', compression=compression)
    print(pd.DataFrame(tables['tests']).to_string(index=False))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    main()
