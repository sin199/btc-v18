"""Independent LC04 summary and paired UTC-day block-bootstrap checks."""
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

LAGS = (2, 5)
MODELS = ('A', 'B', 'C', 'R')
SIDES = (0, 1, -1)
MS = 86400000
DAY0 = pd.Timestamp('2024-12-01', tz='UTC').value // 1_000_000
ND = 730
LAST6 = pd.Timestamp('2026-06-01', tz='UTC').value // 1_000_000
PRECISION = 5.1e-9


def require(value, message):
    if not value:
        raise ValueError(message)


def average(values):
    usable = values[np.isfinite(values)]
    return math.fsum(usable) / len(usable) if len(usable) else None


def paired_intervals(days, selected, hit):
    # Columns are A,B,C,R. Each lag has the same calls including missing outcomes.
    obs = np.column_stack([selected[m] for m in MODELS]).astype(np.int64)
    daily = np.zeros((ND, 3, 4), dtype=np.int64)
    np.add.at(daily[:, 0], days, obs)
    for k, lag in enumerate(LAGS, start=1):
        np.add.at(daily[:, k], days, obs * hit[lag][:, None])
    # 104 whole windows plus the first two days of the 105th window.
    cumulative = np.concatenate((np.zeros_like(daily[:1]), daily, daily[:6])).cumsum(axis=0)
    full = cumulative[7:] - cumulative[:ND]
    tail = cumulative[2:ND + 2] - cumulative[:ND]
    starts = np.random.default_rng(2404).integers(ND, size=(10000, 105))
    totals = tail[starts[:, -1]]
    for col in starts[:, :-1].T:
        totals += full[col]
    mins = totals[:, 0].min(axis=0)
    require(np.all(mins > 0), 'Some bootstrap replicates have an empty selection')
    rates = totals[:, 1:] / totals[:, :1]
    point = daily.sum(axis=0)
    estimates = point[1:] / point[:1]
    intervals = {}
    for j, lag in enumerate(LAGS):
        for i, model in enumerate(MODELS):
            name = 'A' if i == 0 else 'A-' + model
            diff = rates[:, j, 0] - (rates[:, j, i] if i else 0)
            center = estimates[j, 0] - (estimates[j, i] if i else 0)
            low, high = np.quantile(diff, [.025, .975], method='linear')
            intervals[lag, name] = dict(estimate=float(center), lo=float(low), hi=float(high))
    return intervals, dict(zip(MODELS, map(int, mins)))


def compare(report, name, observed, expected, keys):
    frame = observed.set_index(keys)
    require(frame.index.is_unique, f'{name} has duplicate keys')
    counts = {'rows_expected': len(expected), 'rows_found': len(frame),
              'fields_compared': 0, 'fields_matched': 0, 'max_abs_error': {}}
    report['checks'][name] = counts
    differences = report['discrepancies']
    for ident in frame.index.difference(pd.MultiIndex.from_tuples(list(expected))):
        differences.append(f'{name} unexpected row {ident}')
    for ident, results in expected.items():
        if ident not in frame.index:
            differences.append(f'{name} missing row {ident}')
            continue
        for field, ref in results.items():
            actual = float(frame.at[ident, field])
            counts['fields_compared'] += 1
            if ref is None:
                good = math.isnan(actual)
            elif not math.isfinite(actual):
                good = False
            else:
                err = abs(ref - actual)
                maximum = counts['max_abs_error']
                maximum[field] = max(maximum.get(field, 0.0), err)
                good = err <= (0 if isinstance(ref, int) else PRECISION)
            if good:
                counts['fields_matched'] += 1
            else:
                differences.append(f'{name} {ident} {field} computed {ref} reported {actual}')


def calculate(calls, paths, report):
    cols = ['t', 'block', 'side', 'a', 'b', 'c', 'A', 'B', 'C']
    require(calls[cols].notna().all().all(), 'Missing prediction fields')
    require(calls.side.isin([1, -1]).all(), 'Invalid prediction side')
    require(calls[['A', 'B', 'C']].isin([0, 1]).all().all(), 'Nonbinary selection')
    t = calls.t.to_numpy()
    require(np.all((t % 300000) == 0), 'Calls off five-minute boundaries')
    require(np.all(np.diff(t) >= 3600000), 'Order or cooldown violated')
    require(len(t) and t[0] >= DAY0 and t[-1] + 2160000 <= DAY0 + ND * MS, 'Date range')
    times = pd.to_datetime(t, unit='ms', utc=True)
    months = (times.year - 2024) * 12 + times.month - 12
    require(np.array_equal(calls.block, 4 + months // 3), 'Wrong block')
    day = ((t - DAY0) // MS).astype(np.int64)
    require(len(paths) == 2 * len(t) and paths.lag.isin(LAGS).all(), 'Unexpected path count or lag')
    require(not paths.duplicated(['t', 'lag']).any(), 'Duplicate paths')
    require(paths[['hit', 'strict']].isin([0, 1]).all().all(), 'Nonbinary outcome')
    require((paths.strict <= paths.hit).all(), 'Strict success without a direction hit')
    by_lag = {}
    for lag in LAGS:
        aligned = paths.loc[paths.lag == lag].set_index('t').reindex(t)
        require(np.array_equal(aligned.side, calls.side), f'Side or path mismatch at {lag}')
        by_lag[lag] = aligned
    hit = {lag: p.hit.to_numpy(dtype=np.int64) for lag, p in by_lag.items()}
    both = (hit[2] & hit[5]).astype(bool)
    joint = (by_lag[2].strict.to_numpy() == 1) & (by_lag[5].strict.to_numpy() == 1)
    selected = {m: calls[m].to_numpy() == 1 for m in MODELS[:3]}
    selected['R'] = np.ones(len(t), dtype=bool)
    side = calls.side.to_numpy()
    summary = {}
    for model, mask in selected.items():
        for d in SIDES:
            use = mask & (side == d) if d else mask
            for lag, p in by_lag.items():
                summary[model, lag, d] = dict(
                    n=int(use.sum()), hits=int(hit[lag][use].sum()),
                    strict=int(p.strict.to_numpy()[use].sum()), both=int(both[use].sum()),
                    joint=int(joint[use].sum()), net14=average(p.net14.to_numpy(float)[use]),
                    net30=average(p.net30.to_numpy(float)[use]))
    intervals, mins = paired_intervals(day, selected, hit)
    report['counts'] = dict(calls=len(t), paths=len(paths), days=ND,
                            bootstrap_min_n=mins, draws=10000,
                            silent_days={m: ND - len(np.unique(day[mask])) for m, mask in selected.items()})
    report['summary'] = [dict(model=m, lag=l, side=d, **values)
                         for (m, l, d), values in summary.items()]
    report['intervals'] = [dict(lag=l, contrast=c, **values)
                           for (l, c), values in intervals.items()]
    last_rates = {}
    for lag in LAGS:
        last_rates[lag] = {}
        for m, mask in selected.items():
            use = mask & (t >= LAST6)
            last_rates[lag][m] = average(hit[lag][use])
    report['last6_hit_rates'] = last_rates
    report['A_monthly'] = summary['A', 2, 0]['n'] / 24
    gates = {
        'monthly_at_least_20': report['A_monthly'] >= 20,
        'both_rates_at_least_70pct': all(intervals[l, 'A']['estimate'] >= .70 for l in LAGS),
        'positive_lower_bounds_vs_B_C': all(intervals[l, 'A-' + m]['lo'] > 0
                                             for l in LAGS for m in ('B', 'C')),
        'last6_better_than_B_C': all(r['A'] is not None and r[m] is not None and r['A'] > r[m]
                                      for r in last_rates.values() for m in ('B', 'C'))}
    report['direction_gates'] = gates
    report['direction_target'] = all(gates.values())
    report['net30_both_positive'] = all(v is not None and v > 0 for v in
                                        [summary['A', l, 0]['net30'] for l in LAGS])
    return summary, intervals


def run(outdir, dest):
    report = dict(ok=False, checks={}, discrepancies=[], abs_tolerance=PRECISION)
    try:
        def read(name):
            return pd.read_csv(outdir / (name + '.csv'), float_precision='round_trip')
        summary, intervals = calculate(read('calls'), read('paths'), report)
        compare(report, 'summary', read('summary'), summary, ['model', 'lag', 'side'])
        compare(report, 'intervals', read('intervals'), intervals, ['lag', 'contrast'])
        report['ok'] = not report['discrepancies']
    except Exception as exc:
        report['discrepancies'].append(f'{type(exc).__name__} {exc}')
    dest.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    print(json.dumps({k: report[k] for k in ('ok', 'counts', 'checks', 'discrepancies') if k in report}))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('Usage: python verify_stats.py OUTDIR JSON_REPORT')
    raise SystemExit(run(Path(sys.argv[1]), Path(sys.argv[2])))
