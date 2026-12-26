"""Independent EL01 reconstruction from cached minute bars and realized funding.

Run with Python assertions enabled. No signal, pricing or archive code is imported.
"""
from bisect import bisect_right
from hashlib import sha256
import json
from math import isnan
from pathlib import Path
import sys

import numpy as np
import pandas as pd

MINUTE = 60000
START = pd.Timestamp('2023-12-02', tz='UTC').value // 1000000
END = pd.Timestamp('2026-12-01', tz='UTC').value // 1000000
LAST = END - 75 * MINUTE
HORIZONS = (15, 30, 60)
LIMIT = 1e-7  # absolute bp tolerance


def market(cache):
    # Only check months that can contribute to test prices, including month edges.
    minutes, rates = [], []
    for period in pd.period_range('2023-12', '2026-11', freq='M'):
        lo = period.start_time.value // 1000000
        hi = (period + 1).start_time.value // 1000000
        for tag, step in [('bt1', MINUTE), ('fees', 480 * MINUTE)]:
            with np.load(cache / f'{tag}-{period}.npz', allow_pickle=False) as data:
                x = data['bars']
                assert sha256(x.tobytes()).hexdigest() == str(data['normalized'])
            assert np.isfinite(x).all()
            expected = np.arange(lo, hi, step)
            if tag == 'fees':
                assert x.shape == (len(expected), 3) and (x[:, 1] == 8).all()
                assert np.max(np.abs(x[:, 0] - expected)) <= 1000
                rates.extend(zip(expected.tolist(), x[:, 2].tolist()))
            else:
                assert x.shape == (len(expected), 7) and np.array_equal(x[:, 0], expected)
                assert (x[:, 5] >= 0).all()
                c = np.rint(x[:, 1:5] * 100).astype(np.int64)
                assert np.max(np.abs(x[:, 1:5] * 100 - c)) < 1e-6
                assert (c[:, 2] > 0).all() and (c[:, 1] >= c[:, 2]).all()
                assert ((c[:, 1] >= np.maximum(c[:, 0], c[:, 3])) &
                        (c[:, 2] <= np.minimum(c[:, 0], c[:, 3]))).all()
                minutes.append(np.column_stack([c, (x[:, 5] > 0).astype(np.int64)]))
    o, h, l, c, active = np.concatenate(minutes).T
    origin = int(rates[0][0])
    assert origin + len(c) * MINUTE == END
    payments = {}
    for stamp, rate in rates:
        if stamp <= START:
            continue
        k = (stamp - origin) // MINUTE - 1
        payments[stamp] = int(c[k]) * rate if active[k] else float('nan')
    return origin, o, h, l, c, active, payments


def touch(high, low, price):
    # All prices in integer cents. An exact touch counts.
    up = high * 500 >= price * 501
    down = low * 500 <= price * 499
    if up and down:
        return 2
    return 1 if up else -1 if down else 0


def first_touch(begin, entry, h, l, active, close, price):
    if not active[begin:entry+30].all():
        return False, 3, -1
    late = bool(touch(h[begin:entry].max(), l[begin:entry].min(), close))
    for minute in range(30):
        index = entry + minute
        sign = touch(h[index], l[index], price)
        if sign:
            return late, sign, minute
    return late, 0, -1


def check(cache, grid, ledger):
    assert __debug__
    origin, o, h, l, close, active, payments = market(cache)
    settlement_dates = sorted(payments)
    source = pd.read_csv(grid, usecols=['t', 'ready', 'quiet', 'side', 'alert', 'raw_alert'])
    source = source[source.t.between(START, LAST)]
    assert np.array_equal(source.t, np.arange(START, LAST + 1, 15 * MINUTE))
    source = source[(source.ready == 1) & (source.quiet == 1)].reset_index(drop=True)
    frame = pd.read_csv(ledger)
    assert set(frame.delay) == {1, 5} and len(frame) == 2 * len(source)
    results = []
    for delay in (1, 5):
        sub = frame[frame.delay == delay].sort_values('t').reset_index(drop=True)
        for key in ('t', 'side', 'alert', 'raw_alert'):
            np.testing.assert_array_equal(sub[key].values, source[key].values, err_msg=key)
        total = dict(delay=delay, rows=len(sub), alerts=int(sub.alert.sum()),
                     raw_alerts=int(sub.raw_alert.sum()), unavailable_paths=0,
                     ambiguous=0, opportunities=0, strict_alerts=0,
                     crossed_funding=0, unavailable_marks=0,
                     unpriced_pairs=0, tested_windows=0, max_error_bp=0.0)
        for r in sub.itertuples(index=False):
            t = int(r.t)
            side = int(r.side)
            assert side in (-1, 0, 1)
            k = (t - origin) // MINUTE
            i = k + delay
            begin = origin + i * MINUTE
            x = int(o[i])
            assert (x / 100 == r.entry) if active[i] else isnan(r.entry)
            late, first, lead = first_touch(k, i, h, l, active, int(close[k-1]), x)
            opportunity = not late and first in (-1, 1) and lead >= 5
            strict = opportunity and side == first
            expect = (late, first, lead, opportunity, strict)
            actual = (r.late, r.first, r.lead, r.opportunity, r.strict)
            assert expect == actual, (t, delay, 'path', expect, actual)
            total['unavailable_paths'] += int(first == 3)
            total['ambiguous'] += int(first == 2)
            total['opportunities'] += int(opportunity)
            total['strict_alerts'] += int(strict and r.alert)
            for minutes in HORIZONS:
                total['tested_windows'] += 1
                j = i + minutes
                ending = begin + minutes * MINUTE
                y = int(o[j])
                observed = getattr(r, f'exit{minutes}')
                assert (y / 100 == observed) if active[j] else isnan(observed)
                priced = bool(active[i] and active[j])
                total['unpriced_pairs'] += int(not priced)
                hit = priced and (y - x) * side > 0
                assert getattr(r, f'right{minutes}') == hit, (t, delay, minutes, 'right')
                fields = ('gross', 'fund', 'net', 'stress')
                amounts = [getattr(r, f'{s}{minutes}') for s in fields]
                if not priced or not side:
                    assert all(isnan(v) for v in amounts), (t, delay, minutes, amounts)
                    continue
                a = bisect_right(settlement_dates, begin)
                b = bisect_right(settlement_dates, ending)
                assert b-a in (0, 1)
                total['crossed_funding'] += b-a
                cash = sum(payments[d] for d in settlement_dates[a:b])
                total['unavailable_marks'] += int(isnan(cash))
                gross = (y - x) * side * 10000 / x
                funding = cash * side * 10000 / x
                expected = [gross, funding] + [
                    (side * (y - x - cash) * 10000 - fee * (x + y)) / x for fee in (7, 15)
                ]
                for field, value, ref in zip(fields, amounts, expected):
                    if isnan(ref):
                        assert isnan(value), (t, delay, minutes, field, value)
                        continue
                    diff = abs(ref - value)
                    assert diff <= LIMIT, (t, delay, minutes, field, value, ref)
                    total['max_error_bp'] = max(total['max_error_bp'], diff)
        results.append(total)
    return results


if __name__ == '__main__':
    assert touch(10020, 9981, 10000) == 1
    assert touch(10019, 9980, 10000) == -1
    assert touch(10020, 9980, 10000) == 2
    assert touch(10019, 9981, 10000) == 0
    folder, grid, ledger, destination = map(Path, sys.argv[1:])
    report = check(folder, grid, ledger)
    with destination.open('x') as f:
        print(json.dumps(report, sort_keys=True, indent=2), file=f)
    print(report)
