"""Independent LC06 static voting limits. Only aggregate diagnostics are emitted."""
import csv
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

POOLS = ('AUV', 'ADUV', 'ADUVG')
FLOORS = (480, 670)
MODELS = 'ADFGUVS'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_inputs(folder):
    calls = {}
    with (folder / 'calls.csv').open(newline='') as f:
        for row in csv.DictReader(f):
            t = row['t']
            require(t and t not in calls, 'missing or duplicate call time')
            calls[t] = {m: int(row[m]) for m in MODELS}
            require(set(calls[t].values()) <= {-1, 1}, 'invalid model sign')
    require(len(calls) == 670, 'wrong number of locked calls')
    outcomes = defaultdict(dict)
    lags = set()
    with (folder / 'paths.csv').open(newline='') as f:
        for row in csv.DictReader(f):
            t, lag, model = (row[k] for k in ('t', 'lag', 'model'))
            require(t in calls and lag and model in calls[t], 'unknown path key')
            lags.add(lag)
            mapping = outcomes[t, lag]
            require(model not in mapping, 'duplicate path')
            actual = Decimal(row['actual'] or '0')
            require(actual in (-1, 0, 1), 'invalid actual')
            mapping[model] = int(actual)
    require(len(lags) == 2, 'expected two delays')
    for t in calls:
        for lag in lags:
            mapping = outcomes[t, lag]
            require(set(mapping) == set(MODELS) and len(set(mapping.values())) == 1,
                    'incomplete or inconsistent path truth')
    return [(call, tuple(outcomes[t, lag]['A'] for lag in sorted(lags)))
            for t, call in calls.items()]


def group_counts(records, pool):
    counts = defaultdict(Counter)
    for call, truth in records:
        counts[tuple(call[m] for m in pool)][truth] += 1
    groups = []
    for c in counts.values():
        def score(sign):
            return tuple(sum(n for pair, n in c.items() if pair[j] == sign)
                         for j in (0, 1))
        groups.append((sum(c.values()), score(1), score(-1)))
    return sorted(groups, reverse=True)


def frontier(pairs):
    # At the same retained size, any point beaten on both axes can be dropped.
    best_y = -1
    for x, y in sorted(pairs, reverse=True):
        if y > best_y:
            yield x, y
            best_y = y


def optimize(groups, minimum):
    states = {0: [(0, 0)]}
    remaining = sum(size for size, _, _ in groups)
    for size, long, short in groups:
        remaining -= size
        candidates = defaultdict(set)
        for n, pairs in states.items():
            if n + remaining >= minimum:
                candidates[n].update(pairs)
            for a, b in frontier({long, short}):
                candidates[n + size].update((x + a, y + b) for x, y in pairs)
        states = {n: list(frontier(pairs)) for n, pairs in candidates.items()}
    return {n: max(min(x, y) for x, y in pairs) for n, pairs in states.items()}


def solve(records):
    for pool in POOLS:
        groups = group_counts(records, pool)
        opt = optimize(groups, min(FLOORS))
        values = []
        for size, long, short in groups:
            values.extend([Fraction(max(sum(long), sum(short)), 2 * size)] * size)
        values.sort(reverse=True)
        for floor in FLOORS:
            rate, n = max((Fraction(hits, n), n) for n, hits in opt.items() if n >= floor)
            bound = sum(values[:floor]) / floor
            require(rate <= bound, 'relaxation below exact optimum')
            yield dict(pool=pool, floor=floor, groups=len(groups), n=n, hits=opt[n],
                       rate=rate, relaxed=bound)


def verify(records, vote):
    supplied = {}
    with vote.open(newline='') as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames == 'pool floor groups n hits rate relaxed'.split(),
                'incorrect vote columns')
        for row in reader:
            key = row['pool'], int(row['floor'])
            require(key not in supplied, 'duplicate vote row')
            supplied[key] = row
    require(len(supplied) == 6, 'expected six vote rows')
    results, errors = [], []
    for expected in solve(records):
        key = expected['pool'], expected['floor']
        require(key in supplied, 'missing vote row')
        for field in ('groups', 'n', 'hits', 'rate', 'relaxed'):
            v = supplied[key][field]
            if field in ('rate', 'relaxed'):
                ok = abs(Fraction(Decimal(v)) - expected[field]) <= Fraction(1, 10**12)
            else:
                ok = int(v) == expected[field]
            if not ok:
                errors.append([*key, field])
        results.append(expected)
    return dict(ok=not errors, rows=results, mismatches=errors)


def main(folder, vote, report):
    checks = verify(read_inputs(Path(folder)), Path(vote))
    Path(report).write_text(json.dumps(checks, indent=2, default=str) + '\n')
    if not checks['ok']:
        raise SystemExit('vote comparison failed')


if __name__ == '__main__':
    main(*sys.argv[1:])
