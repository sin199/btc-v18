"""Independent LC03 paired audit using explicitly expanded circular calendar weeks."""
import argparse
import csv
from datetime import date, timedelta
import json
from pathlib import Path

import numpy as np


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def csv_rows(path):
    with path.open('rt', newline='') as f:
        yield from csv.DictReader(f)


def read_paths(folder):
    clocks = {(e, d): {} for e in 'YBXGUD' for d in (3, 6)}
    clocks.update({('X', d): {} for d in (2, 5)})
    for row in csv_rows(folder / 'paths.csv'):
        t = int(row['t'])
        key = row['model'], int(row['lag'])
        require(key in clocks and t not in clocks[key] and t % 300000 == 0, ('unexpected path', t, key))
        side = int(row['side'])
        require(side in (-1, 1), ('invalid side', t, key))
        if key[0] in ('U', 'D'):
            require(side == (1 if key[0] == 'U' else -1), ('fixed baseline', t, key))
        for field in ('hit', 'first_hit', 'strict', 'joint'):
            require(row[field] in ('0', '1'), (t, key, field))
        clocks[key][t] = row
    grid = sorted(clocks['Y', 3])
    require(len(grid) == 614, ('unexpected scheduled count', len(grid)))
    for key, rows in clocks.items():
        require(sorted(rows) == grid, ('different timing set', key))
    for t in grid:
        for model in 'YBXGUD':
            early, late = (clocks[model, lag][t] for lag in (3, 6))
            require(early['side'] == late['side'], ('changed side by clock', t, model))
            require(int(early['joint']) == int(late['joint']) == int(early['strict']) * int(late['strict']),
                    ('joint strict mismatch', t, model))
        for lag in (3, 6):
            require(clocks['X',lag][t]['side'] == clocks['X',lag-1][t]['side'], ('X side', t, lag))
    return grid, clocks


def recount_changes(folder, grid, clocks):
    expected = {}
    for lag in (3, 6):
        target = clocks['Y', lag]
        for source in ('B', 'X'):
            before = clocks[source, lag]
            for direction in (-1, 0, 1):
                times = [t for t in grid if direction == 0 or int(before[t]['side']) == direction]
                entries = {'n': len(times), 'flips': sum(before[t]['side'] != target[t]['side'] for t in times)}
                for field, prefix in [('hit', ''), ('first_hit', 'first_'), ('strict', 'strict_'), ('joint', 'joint_')]:
                    previous = {t for t in times if int(before[t][field])}
                    current = {t for t in times if int(target[t][field])}
                    require(all(target[t]['side'] != before[t]['side'] for t in previous ^ current),
                            ('same-clock path differs at unchanged direction', source, lag, field))
                    entries[prefix + 'gained'] = len(current - previous)
                    entries[prefix + 'lost'] = len(previous - current)
                entries['net'] = entries['gained'] - entries['lost']
                expected[source, lag, direction] = entries
    seen = set()
    for row in csv_rows(folder / 'changed.csv'):
        key = row['base'], int(row['lag']), int(row['old_side'])
        require(key in expected and key not in seen, ('change keys', key))
        seen.add(key)
        for name, value in expected[key].items():
            require(int(row[name]) == value, ('change count', key, name, value, row[name]))
    require(seen == set(expected), ('missing change rows', set(expected)-seen))
    return len(seen)


def calibration(grid, clocks):
    origin = date(2024, 12, 1)
    days = {origin + timedelta(days=d): d for d in range(730)}
    require(max(days) == date(2026, 11, 30), 'wrong calendar')
    idx = [days[date(1970, 1, 1) + timedelta(days=t // 86400000)] for t in grid]
    names = ['Y', 'Y-B', 'Y-X', 'Y-Xold', 'Y-G']
    keys = [(lag, name) for lag in (3, 6) for name in names]
    # The first column counts scheduled calls, not valid quotes or active days.
    counts = np.zeros((730, 1 + len(keys)), dtype=np.int32)
    for d, t in zip(idx, grid, strict=True):
        counts[d, 0] += 1
        for j, (lag, name) in enumerate(keys, 1):
            delta = int(clocks['Y',lag][t]['hit'])
            if name != 'Y':
                ref = ('X', lag-1) if name == 'Y-Xold' else (name[2:], lag)
                delta -= int(clocks[ref][t]['hit'])
            counts[d, j] += delta
    totals = counts.sum(axis=0)
    require(totals[0] == len(grid), 'unexpected denominator')
    starts = np.random.default_rng(2305).integers(730, size=(10000, 105))
    # Use the same expanded timestamps for every contrast and both arrival delays.
    values = np.empty((len(starts), len(keys)))
    for i in range(0, len(starts), 100):
        week = starts[i:i+100, :, None] + np.arange(7)
        dates = week.reshape(len(week), -1)[:, :730] % 730
        sampled = counts[dates].sum(axis=1)
        require(np.all(sampled[:, 0] > 0), ('empty bootstrap denominator', i))
        values[i:i+len(week)] = sampled[:, 1:] / sampled[:, :1]
    limits = np.quantile(values, (.025, .975), axis=0, method='linear')
    checks = dict(zip(keys, np.column_stack((totals[1:] / totals[0], limits.T)), strict=True))
    return checks, 730 - len(set(idx))


def run(folder):
    grid, clocks = read_paths(folder)
    changed = recount_changes(folder, grid, clocks)
    expected, silent = calibration(grid, clocks)
    seen, largest = set(), 0.0
    for row in csv_rows(folder / 'paired.csv'):
        key = int(row['lag']), row['model']
        require(key in expected and key not in seen, ('paired keys', key))
        seen.add(key)
        for field, v in zip(('estimate', 'lo', 'hi'), expected[key], strict=True):
            err = abs(float(row[field]) - float(v))
            require(err <= 1e-12, ('bootstrap mismatch', key, field, v, row[field]))
            largest = max(largest, err)
    require(seen == set(expected), ('missing comparisons', set(expected)-seen))
    return dict(alerts=len(grid), changed_rows=changed, paired_rows=len(seen), calendar_days=730,
                silent_days=silent, seed=2305, trials=10000, block_days=7, max_abs_error=largest)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('folder', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    result = run(args.folder)
    with args.output.open('x') as out:
        print(json.dumps(result, sort_keys=True, indent=2), file=out)
    print(result)
