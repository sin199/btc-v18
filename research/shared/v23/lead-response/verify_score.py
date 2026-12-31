"""独立复核 LC03 计分。工作目录为 lead-response。

python -B verify_score.py BARS ARC out checks.json
仅使用已存的方向和固定时点，不重训模型，也不导入主计分程序。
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


def utc(year, month=12):
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp()) * 1000


MINUTE = 60_000
BARS_START = utc(2021)
FIRST_START = utc(2023)
START, RECENT, END = utc(2024), utc(2026, 6), utc(2026)
CLOCKS = [(m, (3, 6)) for m in 'YBXGUD'] + [('X', (2, 5))]
MONEY = ('gross', 'funding', 'net14', 'net30')
TOL = Decimal('1e-10')
PINS = {
    'perp.npy': '4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35',
    'settlements.csv': 'dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b',
    'index_gap/rank-market/first.npz': 'c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520',
    'premium/market/waves.csv.gz': '1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d',
    'lead-clock/out/calls.csv': '6be7089888634a68f25990a7db893751d4779c55bb260c2c60c4fde2eff7480d',
    'lead-side/out/calls.csv': 'a735302f6889d4d362f4e63f94249f3077bd58492da4d825b574d4e2dbd2ed9c',
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def source(folder, name):
    path = folder / name
    with path.open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == PINS[name], name)
    return path


def read(path):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8', newline='') as stream:
        rows = csv.DictReader(stream, strict=True)
        cols = rows.fieldnames
        require(cols and len(cols) == len(set(cols)), f'{path.name} header')
        for row in rows:
            require(None not in row and None not in row.values(), (path.name, rows.line_num))
            yield row


def compare(out, name, keys, expected):
    """Reject surplus, missing and duplicate keys or columns. Only money is approximate."""
    def key(r):
        return tuple(str(r[k]) for k in keys.split())

    pending = {key(row): row for row in expected}
    require(len(pending) == len(expected), f'{name} duplicate reference')
    for saved in read(out / (name + '.csv')):
        index = key(saved)
        require(index in pending, f'{name} unexpected or duplicate {index}')
        ref = pending.pop(index)
        require(saved.keys() == ref.keys(), (name, saved.keys() ^ ref.keys()))
        for field, want in ref.items():
            value = saved[field]
            if want is None:
                valid = value == ''
            elif field in MONEY:
                valid = abs(Decimal(value)-want) <= TOL
            elif isinstance(want, str):
                valid = value == want
            else:
                valid = Decimal(value) == int(want)
            require(valid, f'{name} {index} {field} expected {want}, got {value!r}')
    require(not pending, f'{name} missing {len(pending)} rows')
    return len(expected)


def calendar(out):
    # Earlier decisions constrain the entire calendar and the split by agreement.
    parent = Path('..')
    first = [r for r in read(source(parent, 'lead-clock/out/calls.csv')) if r['V'] == '1']
    second = list(read(source(parent, 'lead-side/out/calls.csv')))
    new = list(read(out / 'calls.csv'))
    require(len(first) == len(second) == len(new) == 614, 'fixed schedule')
    calls = []
    for a, b, c in zip(first, second, new, strict=True):
        t, block = int(c['t']), int(c['block'])
        require(all(r['t'] == c['t'] and r['block'] == c['block'] for r in (a, b)), t)
        require(START <= t < END and t % (5*MINUTE) == 0, 'decision clock')
        require(not calls or t - calls[-1]['t'] >= 60*MINUTE, 'spacing')
        d = datetime.fromtimestamp(t//1000, timezone.utc)
        require(block == (12*(d.year-2023) + d.month-12)//3, 'quarter')
        agree = int(len({a['side'], a['d1'], a['fade'], b['X'], b['P']}) == 1)
        require(int(c['agree']) == agree, f'agreement {t}')
        sides = {m: int(c[m]) for m in 'YBXGUD'}
        require(set(sides.values()) <= {-1, 1}, f'missing side {t}')
        require((sides['G'], sides['X'], sides['U'], sides['D']) ==
                (int(a['side']), int(b['X']), 1, -1), f'control {t}')
        calls.append(dict(t=t, block=block, month=d.strftime('%Y-%m'), agree=agree, **sides))
    return calls


def waves(tape, arc):
    """Reconstruct both archived periods before cutting the test window.

    Work in minutes from 2023-12-01. New candidate every five minutes.
    A wave must reach one side first in minutes 5..29 and end at least
    20 bp in that direction. Ties in touch time prefer the earlier anchor.
    """
    archived = {'primary': [], 'recent': []}
    for r in read(source(arc, 'premium/market/waves.csv.gz')):
        if r['window'] in archived:
            archived[r['window']].append(tuple(int(r[k]) for k in ('touch', 'anchor', 'side')))
    selected, counts = [], {}
    for tag, start, end in [('primary', FIRST_START, RECENT), ('recent', RECENT, END)]:
        grid = np.arange((start-FIRST_START)//MINUTE, (end-FIRST_START)//MINUTE-30, 5)
        candidates = []
        for a in range(0, len(grid), 4096):
            j = grid[a:a+4096]
            base = tape[j, 0]
            step = (base+499)//500
            # Include both open prices, exclude the exit candle from touches.
            k = j[:, None] + np.arange(31)
            valid = np.all(tape[k, 4] > 0, axis=1)
            up = tape[k[:, :-1], 1] >= (base + step)[:, None]
            down = tape[k[:, :-1], 2] <= (base - step)[:, None]
            first = np.argmax(up | down, axis=1)  # no hit gives zero, excluded below
            at = (np.arange(len(j)), first)
            sign = up[at].astype(int) - down[at].astype(int)
            good = valid & (first >= 5) & (sign*(tape[j+30, 0]-base) >= step)
            candidates.extend((FIRST_START + int(j[u]+first[u])*MINUTE,
                               FIRST_START + int(j[u])*MINUTE, int(sign[u]))
                              for u in np.flatnonzero(good))
        kept = []
        for event in sorted(candidates):
            if not kept or event[0] >= kept[-1][0] + 60*MINUTE:
                kept.append(event)
        require(kept == archived[tag], f'{tag} reconstructed waves')
        counts[tag] = len(kept)
        selected.extend(x for x in kept if START <= x[0] < END)
    require(len(selected) == len({x[0] for x in selected}) == 10314, 'test waves')
    return selected, counts


class Market:
    def __init__(self, bars, arc):
        perp = np.load(source(bars, 'perp.npy'), allow_pickle=False, mmap_mode='r')
        require(perp.shape == ((END-BARS_START)//MINUTE, 7) and perp.dtype == np.int64,
                'perpetual minute grid')
        self.tape = perp[(FIRST_START-BARS_START)//MINUTE:]
        with np.load(source(arc, 'index_gap/rank-market/first.npz'), allow_pickle=False) as z:
            p, self.delay, count, suspect = (z[k].astype(np.int64) for k in
                                             ('price', 'delay', 'count', 'suspect'))
        for field in (p, self.delay, count, suspect):
            require(field.shape == (len(self.tape),), 'first quote grid')
        self.valid = (suspect == 0) & (self.tape[:, 4] > 0)
        self.traded = (self.valid & (count > 0) & (p > 0) & (p == self.tape[:, 0])
                       & (self.delay >= 0) & (self.delay < MINUTE))
        self.quote = np.where(self.traded & (self.delay < 10000), p, 0)
        self.events, self.cost = [], []
        for i, r in enumerate(read(source(bars, 'settlements.csv'))):
            when = int(r['event_ms'])
            boundary = FIRST_START + i*480*MINUTE
            require(boundary == int(r['boundary']) and abs(when-boundary) <= 1000, 'funding')
            self.events.append(when)
            self.cost.append(Decimal(r['rate']) * Decimal(r['mark']) * 100)  # US cents
        require(len(self.events) == 3288, 'funding calendar')

    def payment(self, a, b):
        # Include events at the exit trade. Exclude events at the entry trade.
        i, j = (bisect_right(self.events, t) for t in (a, b))
        return j-i, sum(self.cost[i:j], Decimal(0))

    def path(self, t, lag):
        a = (t-FIRST_START)//MINUTE
        i, j = a+lag, a+lag+30
        require(0 < a < i < j < len(self.tape), 'receipt clock')
        x, y = int(self.quote[i]), int(self.quote[j])
        start = t + lag*MINUTE + int(self.delay[i])
        stop = t + (lag+30)*MINUTE + int(self.delay[j])
        events = actual = touch = 0
        gross = fee = None
        if x and y:
            actual = (y > x) - (y < x)
            events, cash = self.payment(start, stop)
            gross = Decimal((y-x)*10000)/x
            fee = cash*10000/x

        # Freshness remains anchored to T. The extra minute used for the
        # decision counts against lead time, including any move during it.
        ref = int(self.tape[a-1, 3])
        step = (ref+499)//500
        fresh = int(self.valid[a-1:i].all() and self.tape[a:i, 1].max() < ref+step
                    and self.tape[a:i, 2].min() > ref-step)
        first, timing = -2, 'none'
        if x and self.valid[i:j].all():
            step = (x+499)//500
            # Identify the first up and down touches separately.
            up = next((k for k in range(i, j) if self.tape[k, 1] >= x+step), j)
            down = next((k for k in range(i, j) if self.tape[k, 2] <= x-step), j)
            k = min(up, down)
            first = -1
            if k < j:
                first, touch = k-i, (up < down) - (down < up)
                if (FIRST_START + (k+1)*MINUTE) <= start + 5*MINUTE:
                    timing = 'early'
                elif FIRST_START + k*MINUTE >= start + 5*MINUTE:
                    timing = 'confirmed'
                elif not self.traded[k]:
                    timing = 'uncertain'
                elif FIRST_START + k*MINUTE + int(self.delay[k]) >= start + 5*MINUTE:
                    timing = 'confirmed'
                else:
                    timing = 'early' if abs(int(self.tape[k, 0])-x) >= step else 'uncertain'
        return dict(t=t, lag=lag, entry=x, exit=y, entry_ms=int(self.delay[i]),
                    exit_ms=int(self.delay[j]), actual=actual, fresh=fresh, first=first,
                    touch=touch, timing=timing, events=events, gross=gross, funding=fee)


def assign(path, call, model):
    side = call[model]
    row = dict(path, block=call['block'], month=call['month'], model=model, side=side)
    row['hit'] = int(path['actual'] == side)
    row['first_hit'] = int(path['touch'] == side)
    eligible = row['hit'] and row['first_hit'] and path['fresh']
    row['strict'] = int(eligible and path['timing'] == 'confirmed')
    row['possible'] = int(eligible and path['timing'] in ('confirmed', 'uncertain'))
    row.update(net14=None, net30=None)
    if path['gross'] is not None:
        row['gross'] *= side
        row['funding'] *= side
        row['net14'] = row['gross'] - row['funding'] - 14
        row['net30'] = row['gross'] - row['funding'] - 30
    return row


def summarize(rows):
    priced = [r for r in rows if r['net14'] is not None]
    means = {k: sum(r[k] for r in priced)/len(priced) if priced else None for k in MONEY}

    def count(k):
        return sum(r[k] for r in rows)

    return dict(n=len(rows), hits=count('hit'), both=count('both'), first_hits=count('first_hit'),
                strict=count('strict'), possible=count('possible'), joint=count('joint'),
                joint_upper=count('upper'), priced=len(priced), events=count('events'),
                profitable=sum(r['net14'] > 0 for r in priced),
                timeout=sum(r['first'] == -1 for r in rows),
                unknown=sum(r['first'] == -2 for r in rows),
                double=sum(r['first'] >= 0 and r['touch'] == 0 for r in rows),
                early=sum(r['timing'] == 'early' for r in rows),
                uncertain=sum(r['timing'] == 'uncertain' for r in rows),
                fresh=count('fresh'), **means)


def coverage(rows, catalog, side):
    # Work backwards from each real wave. The receipt here is the scheduled
    # minute, whereas funding and timing above use the actual trade offsets.
    receipt = [p['t'] + p['lag']*MINUTE for p in rows]
    caught = late = wrong = silent = 0
    for touch, anchor, direction in catalog:
        if side and side != direction:
            continue
        k = bisect_right(receipt, touch-5*MINUTE)-1
        if k < 0 or receipt[k] <= touch-30*MINUTE:
            silent += 1
        elif rows[k]['side'] != direction:
            wrong += 1
        else:
            caught += 1
            late += int(receipt[k] > anchor)
    return dict(waves=caught+wrong+silent, caught=caught, late=late, wrong=wrong, silent=silent)


def reconstruct(calls, market, catalog):
    # Only four distinct market paths per original T. The old X clock
    # is a separate pair and never enters a joint count for T+3 / T+6.
    raw = {(c['t'], d): market.path(c['t'], d) for c in calls for d in (2, 3, 5, 6)}
    months = sorted({c['month'] for c in calls})
    require(len(months) == 24, 'UTC months')
    agree = {c['t']: c['agree'] for c in calls}
    paths, summary, recent, monthly, split, wave_rows = [], [], [], [], [], []
    for model, pair in CLOCKS:
        groups = {lag: [] for lag in pair}
        for call in calls:
            a, b = (assign(raw[call['t'], lag], call, model) for lag in pair)
            for p in (a, b):
                p.update(both=a['hit']*b['hit'], joint=a['strict']*b['strict'],
                         upper=a['possible']*b['possible'])
                groups[p['lag']].append(p)
                paths.append(p)
        for lag, rows in groups.items():
            key = dict(model=model, lag=lag)
            for s in (0, 1, -1):
                group = [p for p in rows if not s or p['side'] == s]
                summary.append(dict(**key, side=s, **summarize(group)))
                recent.append(dict(**key, side=s, **summarize([p for p in group if p['t'] >= RECENT])))
                wave_rows.append(dict(**key, side=s, **coverage(rows, catalog, s)))
            for m in months:
                group = [p for p in rows if p['month'] == m]
                monthly.append(dict(**key, month=m, longs=sum(p['side'] == 1 for p in group),
                                    shorts=sum(p['side'] == -1 for p in group), **summarize(group)))
            for flag in (0, 1):
                group = [p for p in rows if agree[p['t']] == flag]
                split.append(dict(**key, agree=flag, **summarize(group)))
    return dict(paths=paths, summary=summary, recent=recent, month=monthly, waves=wave_rows,
                agree=split), raw


def main(bars, arc, out, destination):
    calls = calendar(out)
    market = Market(bars, arc)
    catalog, periods = waves(market.tape, arc)
    tables, raw = reconstruct(calls, market, catalog)
    keys = dict(paths='model lag t', summary='model lag side', recent='model lag side',
                month='model lag month', waves='model lag side', agree='model lag agree')
    matched = {k: compare(out, k, keys[k], rows) for k, rows in tables.items()}
    clocks = []
    for lag in (2, 3, 5, 6):
        rows = [p for p in raw.values() if p['lag'] == lag]
        clocks.append(dict(lag=lag, paths=len(rows), priced=sum(p['gross'] is not None for p in rows),
                           funding_events=sum(p['events'] for p in rows),
                           flat=sum(p['actual'] == 0 and p['gross'] is not None for p in rows),
                           fifth_minute=sum(p['first'] == 5 for p in rows),
                           uncertain=sum(p['timing'] == 'uncertain' for p in rows),
                           fresh=sum(p['fresh'] for p in rows)))
    y = []
    for lag in (3, 6):
        by_side = [r for r in tables['summary'] if r['model'] == 'Y' and r['lag'] == lag]
        all_y = next(r for r in by_side if not r['side'])
        w = next(r for r in tables['waves'] if r['model'] == 'Y' and r['lag'] == lag and not r['side'])
        y.append(dict(lag=lag, both=all_y['both'], joint=all_y['joint'], upper=all_y['joint_upper'],
                      by_side=[{k: r[k] for k in ('side', 'n', 'hits', 'first_hits', 'strict')}
                               for r in by_side],
                      coverage={k: w[k] for k in ('waves', 'caught', 'late', 'wrong', 'silent')},
                      **{k: round(float(all_y[k]), 8) for k in MONEY}))
    result = dict(ok=True, matched=matched, calls=len(calls), agree=sum(c['agree'] for c in calls),
                  independent_market_paths=len(raw), reconstructed_waves=periods,
                  test_waves=len(catalog), clocks=clocks, Y=y, bp_atol=float(TOL))
    text = json.dumps(result, sort_keys=True, indent=2, allow_nan=False)
    if str(destination) == '-':
        print(text)
    else:
        with destination.open('x', encoding='utf-8') as stream:
            stream.write(text + '\n')


if __name__ == '__main__':
    if len(sys.argv) != 5:
        raise SystemExit('python -B verify_score.py BARS ARC out checks.json')
    main(*map(Path, sys.argv[1:]))
