"""LC02 独立核验。工作目录为 lead-side，运行 python -B verify.py BARS ARC out checks.json。

不调用主程序及其上游工具。复算训练只使用锁定的 V 时点、两市场分钟线和必要
的训练标签。复算结束后才取原方向对照，独立核验模拟路径、费用、汇总及区间。
"""
import csv
import gzip
import hashlib
import json
import sys
from bisect import bisect_right
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
from scipy.linalg import solve


def instant(year, month=12):
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp()) * 1000


M = 60_000
DAY = 1440 * M
BASE = instant(2021)
BOUND = sorted(instant(y, m) for y in range(2023, 2027) for m in (3, 6, 9, 12)
               if instant(2023) <= instant(y, m) <= instant(2026))
START, STOP = BOUND[4], BOUND[12]
CALENDAR = Path('../lead-clock/out/calls.csv')
LAGS = (2, 5)
PINS = {
    'perp.npy': '4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35',
    'spot.npy': 'a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608',
    'first.npz': 'c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520',
    'settlements.csv': 'dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b',
    'waves.csv.gz': '1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d',
    'calls.csv': '6be7089888634a68f25990a7db893751d4779c55bb260c2c60c4fde2eff7480d',
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def pinned(path):
    with path.open('rb') as f:
        check(hashlib.file_digest(f, 'sha256').hexdigest() == PINS[path.name], path.name)
    return path


def records(path):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f, strict=True)
        names = reader.fieldnames
        check(names and len(names) == len(set(names)), f'header {path.name}')
        for r in reader:
            check(None not in r and None not in r.values(), (path.name, reader.line_num))
            yield r


def match(path, keys, expected, tolerance=1e-10):
    """Exactly one row per key, no ignored fields. Only continuous values allow rounding."""
    def index(row):
        return tuple(str(row[k]) for k in keys.split())

    todo = {index(r): r for r in expected}
    check(len(todo) == len(expected), f'duplicate expected row in {path.name}')
    for row in records(path):
        key = index(row)
        check(key in todo, f'{path.name} unexpected {key}')
        ref = todo.pop(key)
        check(row.keys() == ref.keys(), (path.name, row.keys() ^ ref.keys()))
        for name, target in ref.items():
            actual = row[name]
            if isinstance(target, (float, np.floating, Decimal)):
                good = abs(float(actual) - float(target)) <= tolerance
            elif target is None:
                good = actual == ''
            elif isinstance(target, str):
                good = target == actual
            else:
                good = Decimal(actual) == int(target)
            check(good, f'{path.name} {key} {name} expected {target}, got {actual!r}')
    check(not todo, f'{path.name} missing {len(todo)} rows')
    return len(expected)


class Market:
    def __init__(self, bars, arc):
        self.perp, self.spot = (np.load(pinned(bars / name), mmap_mode='r', allow_pickle=False)
                                for name in ('perp.npy', 'spot.npy'))
        check(self.perp.shape == self.spot.shape == ((STOP - BASE) // M, 7), 'minute grid')
        check(self.perp.dtype == self.spot.dtype == np.int64, 'integer minute bars')
        size = (STOP - BOUND[0]) // M
        self.tape = self.perp[-size:]
        with np.load(pinned(arc / 'index_gap/rank-market/first.npz'), allow_pickle=False) as z:
            price, count, suspect, self.delay = (z[k].astype(np.int64) for k in
                                                ('price', 'count', 'suspect', 'delay'))
        for a in (price, count, suspect, self.delay):
            check(a.shape == (size,), 'first trade calendar')
        self.clean = (suspect == 0) & (self.tape[:, 4] > 0)
        self.first = (self.clean & (count > 0) & (price == self.tape[:, 0]) &
                      (price > 0) & (self.delay >= 0) & (self.delay < M))
        self.quote = np.where(self.first & (self.delay < 10_000), price, 0)
        # The half-open interval [T-241, T) must contain no missing bars.
        gap = (self.perp[:, 4] <= 0) | (self.spot[:, 4] <= 0)
        self.gaps = np.flatnonzero(gap)

    def available(self, times):
        i = (times - BASE) // M
        check(i.min() >= 241 and i.max() < len(self.perp), 'history')
        return self.gaps.searchsorted(i) == self.gaps.searchsorted(i - 241)

    def training(self):
        # Cache only the union of potential training periods. Eligibility uses
        # complete history and prices at both endpoints of both delays.
        t = np.arange(BOUND[0], BOUND[11] - 7 * DAY, 5 * M)
        i = (t - BOUND[0]) // M
        p = self.quote[i[:, None] + np.array([2, 5, 32, 35])]
        keep = self.available(t) & (p > 0).all(axis=1)
        labels = np.sign(p[keep, 2:] - p[keep, :2])
        return t[keep], labels

    def design(self, times):
        check(self.available(times).all(), 'feature gap')
        x = np.empty((len(times), 42))
        for begin in range(0, len(times), 2048):
            at = (times[begin:begin+2048] - BASE) // M
            left = at[:, None] + np.arange(-240, 0)
            cols = []
            for market in (self.perp, self.spot):
                high, low, vol, buy = (market[left, k] for k in (1, 2, 4, 5))
                close = market[at - 1, 3]
                q240 = vol.sum(axis=1)
                for n in (5, 15, 60, 240):
                    h = high[:, -n:].max(axis=1)
                    l = low[:, -n:].min(axis=1)
                    volume = vol[:, -n:].sum(axis=1)
                    f = 2 * buy[:, -n:].sum(axis=1) / volume - 1
                    cols.extend([(close / market[at-n-1, 3] - 1) * 10000,
                                 (2*close - h - l) / np.maximum(h - l, 1), f])
                    if n < 240:
                        cols.append(f * np.log((240 * volume) / (n * q240)))
            for j in (0, 4, 8, 12):
                dr, df = cols[15+j] - cols[j], cols[17+j] - cols[j+2]
                cols.extend([dr, df, dr * np.abs(df)])
            x[begin:begin+len(at)] = np.round(np.column_stack(cols), 6)
        check(np.isfinite(x).all(), 'nonfinite feature')
        return x


def calendar():
    selected = [(int(row['t']), int(row['block'])) for row in records(pinned(CALENDAR))
                if row['V'] == '1']
    t, block = np.array(selected, dtype=np.int64).T
    check(len(t) == 614 and np.all(np.diff(t) >= 60*M), 'V frequency')
    check(np.all(t % (5*M) == 0), 'five minute boundary')
    for when, b in selected:
        check(4 <= b <= 11 and BOUND[b] <= when < BOUND[b+1] - 60*M, (when, b))
    return t, block


def refit(market, out):
    t, block = calendar()
    grid, y = market.training()
    x, test = market.design(grid), market.design(t)
    calls = [dict(t=int(v), block=int(b)) for v, b in zip(t, block, strict=True)]
    folds, diagnostics, coefficients = [], [], []
    for b in range(4, 12):
        cut = BOUND[b] - 7*DAY
        i, j = grid.searchsorted([BOUND[b-4], cut])
        pred = np.flatnonzero(block == b)
        check(len(pred) and i < j and grid[i] >= BOUND[b-4], 'fold beginning')
        maturity = int(grid[j-1] + 35*M + 9999)
        check(grid[j-1] < cut and maturity < BOUND[b] <= t[pred[0]], 'fold end')
        # Eliminate RMS scaling algebraically. In raw coordinates the
        # diagonal penalty is 0.1 times each column's sum of squares.
        gram = x[i:j].T @ x[i:j]
        rhs = x[i:j].T @ y[i:j]
        check(np.all(gram.diagonal() > 0), 'zero training RMS')
        diagnostics.append(dict(block=b, train=int(j-i), last_label_ms_at_most=maturity,
                                cutoff_ms=cut, first_test_ms=int(t[pred[0]]),
                                labels=[np.bincount(v+1, minlength=3).tolist() for v in y[i:j].T]))
        for model, n in [('P', 15), ('X', 42)]:
            a = gram[:n, :n]
            w = solve(a + np.diag(0.1 * a.diagonal()), rhs[:n], assume_a='pos')
            scale = np.sqrt(a.diagonal() / (j-i))
            for k, rms in enumerate(scale):
                coefficients.append(dict(block=b, model=model, index=k, scale=rms,
                                         w2=w[k, 0]*rms, w5=w[k, 1]*rms))
            scores = test[pred, :n] @ w
            for k, (fast, slow) in zip(pred, scores, strict=True):
                calls[k]['score_' + model + '2'] = fast
                calls[k]['score_' + model + '5'] = slow
                calls[k][model] = 1 if fast + slow >= 0 else -1
            folds.append(dict(block=b, model=model, n=j-i, first_train=grid[i],
                              last_train=grid[j-1], first_test=t[pred[0]], last_test=t[pred[-1]],
                              n_test=len(pred)))
    match(out / 'coefficients.csv', 'block model index', coefficients)
    match(out / 'fit.csv', 'block model', folds)
    match(out / 'calls.csv', 't', calls)
    check([int(r['t']) for r in records(out / 'calls.csv')] == t.tolist(), 'decision order')
    return calls, diagnostics


MODELS = ('X', 'P', 'G', 'R', 'D1', 'F', 'U', 'D')
MONEY = ('gross', 'funding', 'net14', 'net30')


def directions(market, calls):
    old = {int(r['t']): r for r in records(pinned(CALENDAR)) if r['V'] == '1'}
    for row in calls:
        t = row['t']
        origin = old[t]
        i = (t - BASE) // M
        fade = int(np.sign(market.perp[i-61, 3] - market.perp[i-1, 3]))
        check(fade == int(origin['fade']), f'one hour at {t}')
        row.update(G=int(origin['side']), R=-int(origin['side']), D1=int(origin['d1']),
                   F=fade, U=1, D=-1)
        check(all(row[m] in (-1, 1) for m in MODELS), f'missing side at {t}')


def funding(bars):
    events, paid = [], []
    for r in records(pinned(bars / 'settlements.csv')):
        t = int(r['event_ms'])
        check((not events or events[-1] < t) and abs(t-int(r['boundary'])) <= 1000, 'funding')
        events.append(t)
        paid.append(100 * Decimal(r['rate']) * Decimal(r['mark']))
    check(len(events) == 3288, 'funding schedule')
    return events, paid


def settle(market, schedule, t, lag):
    start = (t - BOUND[0]) // M
    i = start + lag
    j = i + 30
    tape, delay = market.tape, market.delay
    entry, end = int(market.quote[i]), int(market.quote[j])
    actual = events = touch = 0
    gross = charge = None
    if entry and end:
        actual = (end > entry) - (end < entry)
        times, paid = schedule
        a, b = (bisect_right(times, BOUND[0] + k*M + int(delay[k])) for k in (i, j))
        events = b - a
        gross = Decimal((end-entry)*10000) / entry
        charge = sum(paid[a:b], Decimal(0)) * 10000 / entry

    # 20 bp is 1/500. Integer cents require rounding the absolute step up.
    previous = int(tape[start-1, 3])
    step = (previous+499) // 500
    fresh = int(market.clean[start-1:i].all() and
                tape[start:i, 1].max() < previous + step and
                tape[start:i, 2].min() > previous - step)
    first, timing = -2, 'none'
    if entry and market.clean[i:j].all():
        step = (entry+499) // 500
        first = -1
        for k in range(i, j):
            up = tape[k, 1] >= entry + step
            down = tape[k, 2] <= entry - step
            if up or down:
                first, touch = k-i, int(up)-int(down)
                timing = 'early' if first < 5 else 'confirmed'
                if first == 5:
                    # The 10s execution limit does not apply to this timing test.
                    if not market.first[k]:
                        timing = 'uncertain'
                    elif delay[k] < delay[i]:
                        already = abs(int(tape[k, 0])-entry) >= step
                        timing = 'early' if already else 'uncertain'
                break
    return dict(t=t, lag=lag, entry=entry, exit=end, entry_ms=int(delay[i]),
                exit_ms=int(delay[j]), actual=actual, first=first, touch=touch,
                fresh=fresh, timing=timing, events=events, gross=gross, funding=charge)


def as_side(p, side):
    r = dict(p, side=side)
    hit = int(side == p['actual'])
    first_hit = int(side == p['touch'])
    ok = hit and first_hit and p['fresh']
    r.update(hit=hit, first_hit=first_hit, strict=int(ok and p['timing'] == 'confirmed'),
             possible=int(ok and p['timing'] in ('confirmed', 'uncertain')))
    r.update(net14=None, net30=None)
    if p['gross'] is not None:
        r['gross'] *= side
        r['funding'] *= side
        r['net14'] = r['gross'] - r['funding'] - 14
        r['net30'] = r['gross'] - r['funding'] - 30
    return r


def paths(market, schedule, calls, out):
    table = []
    for row in calls:
        t = row['t']
        month = datetime.fromtimestamp(t//1000, timezone.utc).strftime('%Y-%m')
        pair = [settle(market, schedule, t, d) for d in LAGS]
        for m in MODELS:
            a, b = (as_side(p, row[m]) for p in pair)
            for p in (a, b):
                p.update(model=m, block=row['block'], month=month, both=a['hit']*b['hit'],
                         joint=a['strict']*b['strict'], upper=a['possible']*b['possible'])
                table.append(p)
    match(out / 'paths.csv', 't model lag', table)
    return table


def coverage(arc, calls, out):
    waves = {}
    for r in records(pinned(arc / 'premium/market/waves.csv.gz')):
        t = int(r['touch'])
        if START <= t < STOP:
            a, d = int(r['anchor']), int(r['side'])
            check(t not in waves and t % M == 0 and d in (-1, 1), 'wave identity')
            check(5*M <= t-a < 30*M, 'wave window')
            waves[t] = a, d
    check(len(waves) == 10314, 'wave count')
    rows = []
    for lag in LAGS:
        # Construct eligible clock minutes explicitly. The one-hour spacing
        # rules out competing signals for the same touch.
        owner = {}
        for row in calls:
            r = row['t'] + lag*M
            for offset in range(5, 30):
                moment = r + offset*M
                check(moment not in owner, 'overlapping alerts')
                if moment in waves:
                    owner[moment] = (row, r)
        for model in MODELS:
            for side in (0, 1, -1):
                caught = wrong = late = silent = 0
                for t, (anchor, direction) in waves.items():
                    if side and direction != side:
                        continue
                    if t not in owner:
                        silent += 1
                    elif owner[t][0][model] != direction:
                        wrong += 1
                    else:
                        caught += 1
                        late += int(owner[t][1] > anchor)
                rows.append(dict(model=model, lag=lag, side=side, waves=caught+wrong+silent,
                                 caught=caught, late=late, wrong=wrong, silent=silent))
    match(out / 'waves.csv', 'model lag side', rows)
    return rows


def stats(group):
    priced = [p for p in group if p['net14'] is not None]
    mean = {k: sum(p[k] for p in priced)/len(priced) if priced else None for k in MONEY}

    def total(k):
        return sum(p[k] for p in group)

    return dict(n=len(group), hits=total('hit'), both=total('both'),
                first_hits=total('first_hit'), strict=total('strict'), possible=total('possible'),
                joint=total('joint'), joint_upper=total('upper'), priced=len(priced),
                events=total('events'), profitable=sum(p['net14'] > 0 for p in priced),
                timeout=sum(p['first'] == -1 for p in group),
                unknown=sum(p['first'] == -2 for p in group),
                double=sum(p['first'] >= 0 and not p['touch'] for p in group),
                early=sum(p['timing'] == 'early' for p in group),
                uncertain=sum(p['timing'] == 'uncertain' for p in group),
                fresh=total('fresh'), **mean)


def breakdown(table, out):
    months = sorted({p['month'] for p in table})
    check(len(months) == 24, 'missing month')
    summaries, recent, monthly = [], [], []
    for m in MODELS:
        for lag in LAGS:
            sample = [p for p in table if p['model'] == m and p['lag'] == lag]
            check(len(sample) == 614, 'missing observation')
            for s in (0, 1, -1):
                group = [p for p in sample if not s or p['side'] == s]
                key = dict(model=m, lag=lag, side=s)
                summaries.append(dict(**key, **stats(group)))
                recent.append(dict(**key, **stats([p for p in group if p['t'] >= BOUND[10]])))
            for month in months:
                group = [p for p in sample if p['month'] == month]
                monthly.append(dict(model=m, lag=lag, month=month,
                                    longs=sum(p['side'] > 0 for p in group),
                                    shorts=sum(p['side'] < 0 for p in group), **stats(group)))
    for name, rows, k in [('summary', summaries, 'side'), ('recent', recent, 'side'),
                          ('month', monthly, 'month')]:
        match(out / (name + '.csv'), 'model lag ' + k, rows)
    return summaries, recent, monthly


def changes(table, out):
    rows = []
    for d in LAGS:
        ref = {p['t']: p for p in table if p['model'] == 'G' and p['lag'] == d}
        for m in MODELS:
            if m == 'G':
                continue
            cur = {p['t']: p for p in table if p['model'] == m and p['lag'] == d}
            check(ref.keys() == cur.keys(), f'paired times {m} {d}')
            for s in (0, 1, -1):
                times = {t for t in ref if not s or ref[t]['side'] == s}
                flips = {t for t in times if ref[t]['side'] != cur[t]['side']}
                row = dict(model=m, lag=d, old_side=s, n=len(times), flips=len(flips))
                for field, prefix in [('hit', ''), ('first_hit', 'first_'),
                                      ('strict', 'strict_'), ('joint', 'joint_')]:
                    before = {t for t in times if ref[t][field]}
                    after = {t for t in times if cur[t][field]}
                    check((before ^ after) <= flips, f'change without flip {field}')
                    row[prefix + 'gained'] = len(after - before)
                    row[prefix + 'lost'] = len(before - after)
                    if field == 'hit':
                        row['net'] = len(after)-len(before)
                rows.append(row)
    match(out / 'changed.csv', 'model lag old_side', rows)
    return rows


def intervals(table, out):
    # Draw the individual dates explicitly, including calendar days with
    # no signal. All models and both lags share each bootstrap draw.
    n = (STOP - START) // DAY
    check(n == 730, 'UTC calendar')
    starts = np.random.default_rng(2304).integers(n, size=(10000, 105))
    models = ('X', 'G', 'P', 'R', 'D1', 'F')
    rows = []
    for lag in LAGS:
        daily = np.zeros((n, len(models)+1), dtype=np.int64)
        for p in table:
            if p['lag'] == lag and p['model'] in models:
                day = (p['t'] - START) // DAY
                daily[day, 0] += int(p['model'] == 'X')
                daily[day, 1+models.index(p['model'])] += p['hit']
        sample = np.empty((len(starts), len(models)))
        for a in range(0, len(starts), 256):
            blocks = starts[a:a+256, :, None] + np.arange(7)
            dates = blocks.reshape(len(blocks), -1)[:, :n] % n
            totals = daily[dates].sum(axis=1)
            check(np.all(totals[:, 0] > 0), 'empty bootstrap draw')
            sample[a:a+len(blocks)] = totals[:, 1:] / totals[:, :1]
        base = daily.sum(axis=0)
        check(base[0] == 614, 'fixed denominator')
        for i, m in enumerate(models):
            values = sample[:, 0].copy()
            estimate = base[1] / base[0]
            label = 'X'
            if i:
                values -= sample[:, i]
                estimate -= base[i+1] / base[0]
                label += '-' + m
            lo, hi = np.percentile(values, (2.5, 97.5))
            rows.append(dict(model=label, lag=lag, estimate=estimate, lo=lo, hi=hi))
    match(out / 'paired.csv', 'model lag', rows, tolerance=1e-12)
    return rows


def main(bars, arc, out, destination):
    market = Market(bars, arc)
    calls, folds = refit(market, out)
    directions(market, calls)
    table = paths(market, funding(bars), calls, out)
    waves = coverage(arc, calls, out)
    summary, recent, month = breakdown(table, out)
    changed = changes(table, out)
    paired = intervals(table, out)

    def report(lag):
        side = [r for r in summary if r['model'] == 'X' and r['lag'] == lag]
        key = lambda r: r['model'] == 'X' and r['lag'] == lag
        all_x = next(r for r in side if not r['side'])
        flips = next(r for r in changed if key(r) and not r['old_side'])
        w = next(r for r in waves if key(r) and not r['side'])
        return dict(lag=lag, priced=all_x['priced'], funding_events=all_x['events'],
                    net14_bp=round(float(all_x['net14']), 8),
                    net30_bp=round(float(all_x['net30']), 8),
                    old_to_X={k: flips[k] for k in ('flips', 'gained', 'lost', 'net')},
                    coverage={k: w[k] for k in ('waves', 'caught', 'late', 'wrong', 'silent')},
                    by_side=[dict(side=r['side'], n=r['n'], hits=r['hits'],
                                  at_least_70pct=(r['n'] > 0 and 10*r['hits'] >= 7*r['n']))
                             for r in side])

    counts = dict(fit=2*len(folds), coefficients=(15+42)*len(folds), calls=len(calls), paths=len(table), waves=len(waves),
                  summary=len(summary), recent=len(recent), month=len(month),
                  changed=len(changed), paired=len(paired))
    observed = [p for p in table if p['model'] == 'X']
    result = dict(ok=True, matched=counts, models_refit=2*len(folds), folds=folds,
                  direction_checks=2*len(calls), score_checks=4*len(calls),
                  score_and_bp_atol=1e-10, paired_atol=1e-12, shared_draws=10_000,
                  fifth_minute=sum(p['first'] == 5 for p in observed),
                  monthly_mean=len(calls)/24,
                  months_at_least_20=sum(r['n'] >= 20 for r in month
                                         if r['model'] == 'X' and r['lag'] == 2),
                  X=[report(d) for d in LAGS])
    with destination.open('x', encoding='utf-8') as f:
        json.dump(result, f, sort_keys=True, allow_nan=False, indent=2)
        f.write('\n')


if __name__ == '__main__':
    if len(sys.argv) != 5:
        raise SystemExit('python -B verify.py BARS ARC out checks.json')
    main(*map(Path, sys.argv[1:]))
