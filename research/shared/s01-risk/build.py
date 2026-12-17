"""Rebuild the point-in-time risk scores. Optional when using the saved inputs."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

for name in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[name] = '1'

HERE = Path(__file__).resolve().parent
B2 = HERE.parents[1] / 'codex-b/versions'
sys.path.insert(0, str(B2))

import numpy as np
import pandas as pd
from signals import D, N, START, T, BAR_MS, node, logistic, refit15, check_inputs
from features import load


def labels(bars, i, side, line):
    # Review on i+1. Label only after i+6. Final candidates may still be pending.
    review = bars[i + 1, 4]
    valid = side * (review - line) > 0
    mature = i + 6 < len(bars)
    right = np.zeros(len(i), bool)
    touched = np.zeros(len(i), bool)
    j = i[mature]
    right[mature] = side[mature] * (bars[j + 6, 4] - review[mature]) > 0
    path = bars[j[:, None] + np.arange(2, 7), 4]
    touched[mature] = (side[mature, None] * (path - line[mature, None]) <= 0).any(1)
    return valid, right, touched


def rolling(history, k, bars, tmp, bounds):
    node(history, k, tmp, 'design')
    training = []
    seeds = refit15(tmp / f'{k}-design.bin', bars, training)
    bounds.extend(dict(venue=k, **s) for s in training)
    (tmp / f'{k}-seeds.json').write_text(json.dumps(seeds))
    node(history, k, tmp, 'confirm')
    fv = pd.read_json(tmp / f'{k}-features.json', precise_float=True)
    i, line = fv.i.to_numpy(), fv.limit.to_numpy()
    np.testing.assert_array_equal(i, [s[0] for s in seeds])
    side = np.array([s[1] for s in seeds])
    x = np.stack(fv.vector)
    valid, right, touched = labels(bars, i, side, line)
    chunks = []
    for day in range(185, 365, 30):
        train = np.flatnonzero(valid & (i + 6 < day * D))
        test = np.flatnonzero((i >= day * D) & (i < (day + 30) * D))
        last = i[train].max() + 6
        assert last < day * D <= i[test].min()
        bounds.append(dict(model='R17x', venue=k, day=day, train_n=len(train),
                           train_last_end=last, test_first=i[test].min(), cut=0.))
        direction = logistic(x, right, train, test, .003, .05)
        risk = logistic(x, touched, train, test, .003, .05)
        rate = touched[train].mean()
        chunks.append(pd.DataFrame(dict(i=i[test], side=side[test], limit=line[test],
                                        valid=valid[test], direction=direction,
                                        danger=risk - np.log(rate / (1-rate)),
                                        passed=valid[test] & (direction > 0))))
    out = pd.concat(chunks, ignore_index=True)
    saved = pd.read_csv(B2 / 'results/refit.csv')
    pd.testing.assert_frame_equal(out[out.i >= START].reset_index(drop=True),
        saved.loc[saved.venue == k, out.columns].reset_index(drop=True), rtol=1e-11, atol=1e-11)
    return out.assign(source='R17x', venue=k)


def legacy(history, k, bars):
    r = pd.read_csv(history / f'versions/v17/study/{k}-replay.csv', float_precision='round_trip')
    np.testing.assert_array_equal(r['at'], T + (r.i + 2) * BAR_MS)
    np.testing.assert_array_equal(r.due, T + (r.i + 7) * BAR_MS)
    np.testing.assert_array_equal(r.reference, bars[r.i + 1, 4])
    flags = labels(bars, r.i.to_numpy(), r.s.to_numpy(), r.limit.to_numpy())
    for a, b in zip(flags, [r.valid, r.ok, r.hit]):
        np.testing.assert_array_equal(a, b)
    return pd.DataFrame(dict(i=r.i, side=r.s, limit=r.limit, valid=r.valid, direction=r.dir,
                             danger=r.danger, passed=r.passDir, source='V17.1', venue=k))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('history', type=Path)
    p.add_argument('--output', type=Path, default=HERE / 'inputs')
    args = p.parse_args()
    history = args.history.resolve()
    check_inputs(history)
    args.output.mkdir(parents=True, exist_ok=True)
    bounds, groups = [], []
    for k in ('bn', 'okx'):
        bars = load(k)
        assert len(bars) == N
        with tempfile.TemporaryDirectory() as tmp:
            groups.extend([rolling(history, k, bars, Path(tmp), bounds), legacy(history, k, bars)])
    q = pd.concat(groups, ignore_index=True)
    assert (q.i >= 185*D).all() and not q.duplicated(['venue', 'source', 'i']).any()
    q.to_csv(args.output / 'scores.csv.gz', index=False, compression={'method':'gzip', 'mtime':0})
    pd.DataFrame(bounds).to_csv(args.output / 'bounds.csv', index=False)
    print('PASS: aligned B2 refits, V17.1 timestamps and native labels', len(q), 'candidates')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Enable assertions')
    main()
