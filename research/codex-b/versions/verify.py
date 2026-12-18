"""Independently reconstruct event matching, simulated PnL and issuance from saved results."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from signals import BAR_MS, D, HERE, N, RESEARCH, START, STOP, T
from features import load


def event_windows(bars):
    close = bars[:, 4]
    changes = np.r_[np.zeros(12), 1e4 * (close[12:] - close[:-12]) / close[:-12]]
    for end in np.flatnonzero(abs(changes) >= 100 - 1e-8):
        if end < START + 12:
            continue
        side = int(np.sign(changes[end]))
        if (side * changes[end - 12:end] >= 100 - 1e-8).any():
            continue
        anchor = close[end - 12]
        eligible = []
        for i in range(end - 12, end - 1):
            if side * (close[i] - anchor) >= anchor * (0.0025 - 1e-12):
                break
            if side * (close[end] - close[i]) < (0.0075 - 1e-12) * close[i]:
                continue
            entry = bars[i + 2, 1]
            if side * (close[end] - entry) >= (0.005 - 1e-12) * entry:
                eligible.append(i)
        yield end, side, eligible


def verify_streams(grid):
    assert grid.i.tolist() == list(range(START, STOP))
    expected = np.zeros(len(grid), int)
    next_possible = 0
    for n, (primary, secondary, strong) in enumerate(grid[['V18', 'R17x', 'strong']].values):
        if n < next_possible:
            continue
        if primary or (secondary and secondary != -strong):
            expected[n] = primary or secondary
            next_possible = n + 7
    np.testing.assert_array_equal(grid.Combined, expected)
    for model, seed in [('V17.1', 'V15'), ('R17x', 'R15x')]:
        previous = grid[seed].shift(1).fillna(0)
        assert ((grid[model] == 0) | (grid[model] == previous)).all()


def verify_group(bars, grid, name, group, events, windows, totals):
    i = group.i.to_numpy()
    side = group.s.to_numpy()
    np.testing.assert_array_equal(i, grid.loc[grid[name] != 0, 'i'])
    np.testing.assert_array_equal(side, grid.loc[grid[name] != 0, name])
    assert (abs(side) == 1).all() and (np.diff(i) > 0).all()
    if name == 'SideCooldown':
        for sign in (-1, 1):
            assert (np.diff(i[side == sign]) > 6).all()
    elif name != 'NoCooldown':
        assert (np.diff(i) > 6).all()
    np.testing.assert_array_equal(group.ts_ms, T + (i + 1) * BAR_MS)
    entry = bars[i + 2, 1]
    np.testing.assert_array_equal(group.entry, entry)
    for h, suffix in [(6, '30'), (12, '')]:
        finish = bars[i + h, 4]
        np.testing.assert_array_equal(group['finish' + suffix], finish)
        np.testing.assert_array_equal(group['right' + suffix], side * (finish - bars[i, 4]) > 0)
        gross = side * (finish - entry) * 1e4 / entry
        slip = 2 * (1 + finish / entry)
        fee = 5 * (1 + finish / entry + side * .0002 * (1 - finish / entry))
        np.testing.assert_allclose(group['net' + suffix], gross - slip - fee, atol=1e-8)
    assert group.funded.notna().all()
    issued = dict(zip(i, side))
    reports = {}
    assert len(events) == len(windows)
    for row, (end, s, possible) in zip(events.itertuples(), windows):
        assert row.e == end and row.d == s
        match = next((j for j in possible if issued.get(j) == s and j not in reports), None)
        assert row.hit == (match is not None)
        if row.hit:
            assert row.hitT == T + (match + 1) * BAR_MS
            reports[match] = T + (end + 1) * BAR_MS
    assert reports == dict(zip(group.i[group.hit], group.event_ms[group.hit]))
    for label, s in [('all', 0), ('long', 1), ('short', -1)]:
        q = group[group.s == s] if s else group
        row = totals[totals.side == label].iloc[0]
        assert row.n == len(q) and row.hits == q.hit.sum() and row.correct == q.right.sum()
        np.testing.assert_allclose(row.net_bp, q.net.mean(), atol=1e-8)
        expected_count = (events.d == s).sum() if s else len(events)
        assert row.events == expected_count
        if not s:
            assert row.n + row.observe + row.missing == STOP - START


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'results')
    args = parser.parse_args()

    def read(name):
        return pd.read_csv(args.output / name)

    calls, events = read('alerts.csv.gz'), read('events.csv.gz')
    grid, totals = read('decisions.csv.gz'), read('summary.csv')
    splits = read('splits.csv')
    assert (splits.train_last_end < splits.test_first).all()
    first = splits[splits.model == 'R15x']
    assert (first.train_last_end < first.cal_first).all()
    assert (first.cal_last_end < first.test_first).all()
    assert (splits.train_last_end < splits.day * D).all()
    assert (splits.test_first < N).all()
    archived = pd.read_csv(RESEARCH / 'ref/alerts.csv')
    for venue in ['bn', 'okx']:
        bars = load(venue)
        window = list(event_windows(bars))
        local = grid[grid.venue == venue]
        verify_streams(local)
        for method, group in calls[calls.venue == venue].groupby('method'):
            matches = events[(events.venue == venue) & (events.method == method)]
            rows = totals[(totals.venue == venue) & (totals.method == method)]
            verify_group(bars, local, method, group, matches, window, rows)
            if method in ['V18', 'Neutral']:
                key = 'R15' if method == 'V18' else method
                ref = archived[(archived.k == venue) & (archived.method == key)]
                np.testing.assert_array_equal(group[['i', 's', 'hit']], ref[['i', 's', 'hit']])
        print(f'{venue}: checked {len(window)} events, {len(local)} timestamps')
    print(f'PASS: {len(calls)} alert rows, {len(events)} event rows, {len(splits)} fits')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run verification without -O')
    main()
