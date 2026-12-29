"""Rebuild all archived folds and audit every 289-bar window using browser features."""
import argparse
import json
from pathlib import Path
import subprocess

from d5_model import D, HERE, HORIZONS, STEP, d1, pd
from comparisons import archive, extension
from fit import fit
from train import fit_head


def audit(root, venue):
    b = archive(venue)
    offset, folds = 185, 6
    if venue == 'okx':
        earlier = extension(root / 'extension.csv.gz').tail(365 * D)
        b = pd.concat([earlier, b], ignore_index=True)
        offset, folds = 365, 12
    rows = pd.read_csv(root / venue / 'archive.csv.gz', float_precision='round_trip')
    if len(rows) != ((len(b) - offset * D) - 12 * folds) * 3:
        raise ValueError('incorrect total number of archived decisions')
    cursor = 0
    for part in range(folds):
        start = (offset + part * 30) * D
        stop = start + 30 * D if part + 1 < folds else len(b)
        training = b.iloc[max(0, start - 365 * D):start].reset_index(drop=True)
        cutoff = int(training.t.iat[-1])
        if cutoff + STEP != b.t.iat[start]:
            raise ValueError('training boundary')
        # Supply only the historical prefix to both fitters. Refit D1 on features
        # computed within this prefix, independent of the vectorized replay.
        x = d1.features(training)
        heads = []
        for h in HORIZONS:
            idx, y = d1.targets(training.close.to_numpy(), h)
            if idx[0] < D or idx[-1] + h // 5 >= len(training):
                raise ValueError('D1 target outside training split')
            z = x.to_numpy()[idx]
            heads.append([fit_head(f, z, y, z[::137]) for f in d1.FAMILIES])
        _, weight, cuts = fit(training, 'recent')
        n = 3 * (stop - start - 12)
        g = rows.iloc[cursor:cursor+n]
        if not g.fit_end.eq(cutoff).all():
            raise ValueError('wrong fit in replay')
        columns = ['t', 'h', 'd1', 'd5', 'score', 'cut', 'strong', 'start', 'end', 'actual', 'trend']
        body = dict(venue=venue, bars=b.iloc[start-D:stop].to_dict(orient='records'),
                    names=list(x), d1=heads, w=weight.T.tolist(), cuts=cuts.tolist(),
                    trained=cutoff, rows=list(g[columns].itertuples(index=False, name=None)))
        result = subprocess.run(['node', str(HERE / 'audit_folds.mjs')], check=True,
                                input=json.dumps(body, allow_nan=False).encode(), stdout=subprocess.PIPE)
        audit_row = json.loads(result.stdout)
        if audit_row['n'] != n:
            raise ValueError('unmatched browser observations')
        print(venue, part+1, audit_row, flush=True)
        yield dict(venue=venue, segment=part+1, fit_end=cutoff, **audit_row)
        cursor += n
    if cursor != len(rows):
        raise ValueError('unused rows')


def run(root, output):
    results = pd.DataFrame(row for v in ('okx', 'bn') for row in audit(root, v))
    results.to_csv(output, index=False, mode='x')
    print(results.groupby('venue').agg({'n':'sum', 'maxScoreDiff':'max',
                 'd1Diff':'sum', 'd5Diff':'sum', 'strengthDiff':'sum'}))
    if (results[['d1Diff', 'd5Diff', 'strengthDiff']].to_numpy().any()
            or results.maxScoreDiff.max() > 1e-6):
        raise ValueError('disagreements in historical replay')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('replay_root', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    run(args.replay_root, args.output)
