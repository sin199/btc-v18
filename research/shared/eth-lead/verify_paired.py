"""Scalar EL01B price checks, then independent aggregation by alert week."""
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
MIN = 60000
WEEK = 7 * 1440 * MIN


def inputs(cache):
    prices, fees = [], {}
    with (BASE / 'sources.csv').open() as f:
        sources = sorted(csv.DictReader(f), key=lambda s: s['month'])
    for row in sources:
        if row['tag'] not in ('bt1', 'fees'):
            continue
        with np.load(cache / (row['tag'] + '-' + row['month'] + '.npz')) as file:
            data = file['bars']
        assert sha256(data.tobytes()).hexdigest() == row['normalized']
        if row['tag'] == 'bt1':
            prices.append(data[:, [0, 1, 4, 5]])
        else:
            for stamp, hours, rate in data:
                slot = round(stamp / (480 * MIN)) * 480 * MIN
                assert hours == 8 and abs(slot - stamp) <= 1000 and slot not in fees
                fees[slot] = rate
    p = np.concatenate(prices)
    assert np.all(np.diff(p[:, 0]) == MIN)
    return p, fees


def run(cache):
    prices, fees = inputs(cache)
    bad = pd.read_csv(BASE / 'results/mismatch.csv').open_time.tolist()

    def grade(t, side, delay):
        start = t + delay * MIN
        i = (start - int(prices[0, 0])) // MIN
        j = i + 30
        assert prices[i, 0] == start and prices[j, 0] == start + 30 * MIN
        x, y = [prices[k, 1] if prices[k, 3] else math.nan for k in (i, j)]
        hit = int(side * (y - x) > 0)
        payment = 0.
        for k in range(i + 1, j + 1):
            if prices[k, 0] in fees:
                payment += fees[prices[k, 0]] * prices[k-1, 2] if prices[k-1, 3] else math.nan
        sign = side if side else math.nan
        gross = sign * (y / x - 1) * 10000
        fund = sign * payment * 10000 / x
        net, stress = [gross - fund - cost * (x + y) / x for cost in (7, 15)]
        flagged = int(any(t - 15*MIN <= a <= t + 65*MIN for a in bad))
        return dict(entry=x, exit=y, right=hit, gross=gross, fund=fund, net=net,
                    stress=stress, flagged=flagged)

    folder = BASE / 'matched/scores'
    rebuilt = []
    pairs = pd.read_csv(BASE / 'matched/pairs.csv').to_dict('records')
    for delay in (1, 5):
        for p in pairs:
            r = dict(p, delay=delay)
            r.update(grade(p['t'], p['side'], delay))
            eth = grade(p['t'], p['eth'], delay)
            r.update(eth_hit=eth['right'], eth_net=eth['net'])
            if p['control']:
                other = grade(p['control'], p['side'], delay)
                r.update({'other_' + k: v for k, v in other.items()})
            rebuilt.append(r)
    got = pd.read_csv(folder / 'observations.csv.gz')
    pd.testing.assert_frame_equal(pd.DataFrame(rebuilt)[got.columns], got,
                                  atol=1.e-7, rtol=0, check_dtype=False)
    table = pd.read_csv(folder / 'paired.csv')
    dims = ['period', 'delay', 'side', 'subset']
    assert len(table) == 48 and not table.duplicated(dims).any()
    scopes = {'early': ('2021-12-01', '2023-12-01'), 'main': ('2023-12-02', '2026-12-01')}
    for period, dates in scopes.items():
        begin, end = [pd.Timestamp(a, tz='UTC').value // 1000000 for a in dates]
        count = (end - 75*MIN - begin) // WEEK + 1
        draws = np.random.default_rng(261227).integers(count, size=(10000, count))
        # Equivalent week multiplicities, independent of the vectorized production tally.
        weights = np.array([np.bincount(d, minlength=count) for d in draws])
        for line in table[table.period == period].to_dict('records'):
            group = [a for a in rebuilt if a['period'] == period and a['delay'] == line['delay']
                     and a['side'] and line['side'] in (0, a['side'])]
            tag = line['subset']
            paired = tag in ('matched', 'unflagged')
            if paired:
                group = [r for r in group if r['control'] and (tag == 'matched' or
                         not (r['flagged'] or r['other_flagged']))]
            elif tag == 'unmatched':
                group = [r for r in group if not r['control']]
            else:
                assert tag == 'all'
            assert group

            def values(k):
                return np.array([r[k] for r in group])

            result = dict(n=len(group), btc_hits=values('right').sum(), eth_hits=values('eth_hit').sum(),
                          accuracy=values('right').mean(), net_count=np.isfinite(values('net')).sum(),
                          missing=np.isnan(values('entry') + values('exit')).sum())
            for k in ('gross', 'net', 'stress', 'eth_net'):
                result[k] = np.nanmean(values(k))
            if paired:
                for k in ('other_gross', 'other_net', 'other_stress'):
                    result[k] = np.nanmean(values(k))
                a, b = values('right'), values('other_right')
                n = np.zeros(count, dtype=int)
                delta = n.copy()
                for w, g in zip((values('t') - begin) // WEEK, a - b):
                    n[w] += 1
                    delta[w] += g
                low, high = np.percentile((weights @ delta) / (weights @ n), [2.5, 97.5])
                result.update(other_hits=b.sum(), other_rate=b.mean(), both=((a+b) == 2).sum(),
                              other_net_count=np.isfinite(values('other_net')).sum(),
                              only_alert=(a>b).sum(), only_control=(a<b).sum(), neither=((a+b) == 0).sum(),
                              diff=a.mean()-b.mean(), low=low, high=high)
            for k in set(line) - set(dims):
                np.testing.assert_allclose(result.get(k, np.nan), line[k], atol=1.e-7, rtol=0, err_msg=k)
    return dict(observations=len(got), controls=int((got.control>0).sum()), summary_rows=len(table),
                resamples=10000, seed=261227, absolute_tolerance=1.e-7)


if __name__ == '__main__':
    assert __debug__
    report = run(Path(sys.argv[1]))
    with Path(sys.argv[2]).open('x') as f:
        print(json.dumps(report, indent=2, sort_keys=True), file=f)
    print(report)
