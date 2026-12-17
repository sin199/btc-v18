"""S01. Replay risk calibrators and four policies on fixed venue-specific candidates."""
import argparse
from collections import defaultdict
from itertools import product
from pathlib import Path
import subprocess

from build import HERE, B2, START, T, BAR_MS, load
from risk import fit, paired, profiles, scores
from signals import STOP
from measure import COSTS, SLICES, outcomes, net_bp
from score import events, ledger, pairing, ratio

import numpy as np
import pandas as pd

RULES = ('pass', 'veto_danger', 'veto_G', 'veto_Gplus')


def assess(k, bars, q, key, tables):
    ev = events(bars)
    grid = pd.DataFrame({'j':np.arange(START, STOP)})
    grid['at'] = T + (grid.j + 1) * BAR_MS
    masks = [q.passed, q.passed & ~q.high, q.passed & ~q.high_G, q.passed & ~q.high_Gplus]
    base = None
    for name, mask in zip(RULES, masks):
        q[name] = q.side.where(mask, 0)
        issued = q[mask & (q.j < STOP)]
        i, side = issued.j.to_numpy(), issued.side.to_numpy()
        grid[name] = np.zeros(len(grid), dtype=np.int8)
        grid.loc[i-START, name] = side.astype(np.int8)
        # V18 ledger is used only to match events, never to set the study's costs.
        g = ledger(bars, i, side)
        m = pairing(bars, ev, g)
        if base is None:
            base = m
        tables['events'].append(m[['e','d','t','hit','hitT','reason']].assign(rule=name, **key))
        q[name+'_event'] = q.j.map(dict(zip(i, g.hitT))).astype('Int64')
        for label, sign in SLICES.items():
            selected = q.side == sign if sign else np.ones(len(q), bool)
            subset = (ev.d == sign) if sign else np.ones(len(ev), bool)
            total = int(subset.sum())
            hits = int((subset & m.hit).sum())
            lost = int((subset & base.hit & ~m.hit).sum())
            added = int((subset & ~base.hit & m.hit).sum())
            for minutes, horizon in [(25, 5), (60, 12)]:
                available = selected & (q.j + horizon < len(bars))
                a = q[available & mask]
                dropped = q[available & q.passed & ~mask]
                idx, s = a.j.to_numpy(), a.side.to_numpy()
                pnl = outcomes(k, bars, idx, s, horizon)
                if minutes == 25:
                    np.testing.assert_array_equal(pnl.right, a.right)
                record = dict(**key, side=label, rule=name, minutes=minutes)
                row = dict(**record, n=len(a), right=pnl.right.sum(), accuracy=pnl.right.mean(),
                           touched=a.touched.sum(), touch_rate=a.touched.mean(),
                           dropped=len(dropped), dropped_touched=dropped.touched.sum(),
                           dropped_right=(dropped.side * (bars[dropped.j+horizon, 4] -
                                                         bars[dropped.j, 4]) > 0).sum(),
                           gross_bp=pnl.gross.mean(), net_bp=pnl.net.mean(),
                           funding_missing=pnl.funded.isna().sum(), funded_bp=pnl.funded.mean())
                if minutes == 60:
                    row.update(events=total, hits=hits, capture=ratio(hits, total), lost=lost,
                               added=added, false_alarm=ratio(len(a)-hits, len(a)),
                               missed=total-hits, miss_rate=ratio(total-hits, total),
                               observe=len(grid)-len(a) if not sign else None)
                tables['policies'].append(row)
                for delay, (fee, slip) in product((0,5,10), COSTS):
                    entry = bars[idx + 1 + delay//5, 1]
                    returns = net_bp(entry, bars[idx+horizon, 4], s, fee, slip)
                    tables['stress'].append(dict(**record, delay=delay, fee=fee, slip=slip,
                                                 n=len(a), net_bp=returns.mean() if len(a) else np.nan))
    tables['decisions'].append(grid.assign(**key))
    tables['candidates'].append(q)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'results')
    args = parser.parse_args()
    for folder, filename in [(HERE, 'INPUTS.sha256'), (B2, 'SHA256SUMS'),
                             (B2.parent, 'SHA256SUMS'), (B2.parents[1], 'CHECKSUMS')]:
        subprocess.run(['sha256sum', '--quiet', '-c', filename], check=True, cwd=folder)
    inputs = pd.read_csv(HERE / 'inputs/scores.csv.gz', float_precision='round_trip')
    tables = defaultdict(list)
    for (k, source), data in inputs.groupby(['venue', 'source']):
        bars = load(k)
        key = dict(venue=k, source=source)
        q, bounds = fit(bars, data)
        tables['calibration'].append(dict(**key, **bounds))
        tables['loss'].extend(dict(**key, **r) for r in scores(q))
        tables['tests'].append(dict(**key, primary=source=='R17x', **paired(q)))
        tables['strata'].extend(dict(**key, **r) for r in profiles(q))
        assess(k, bars, q, key, tables)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, items in tables.items():
        value = pd.DataFrame(items) if isinstance(items[0], dict) else pd.concat(items, ignore_index=True)
        zipped = name in ('events', 'decisions', 'candidates')
        path = args.output / (name + ('.csv.gz' if zipped else '.csv'))
        compression = {'method':'gzip','mtime':0} if zipped else None
        value.to_csv(path, index=False, compression=compression, float_format='%.14g')
    print(pd.DataFrame(tables['tests']).to_string(index=False))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Enable assertions')
    main()
