"""Reprice O12 historical warnings independently with Decimal cash flows."""
from argparse import ArgumentParser
from collections import Counter
import csv
from decimal import Decimal as D
import gzip
from pathlib import Path

import numpy as np
from blind import load

STEP = 60_000
SLOT = 480 * STEP


def funding(onset, venue, period, start, last):
    research = onset.parents[2]
    if period == '90d':
        with (research / 'codex-b' / 'data' / f'{venue}-funding.csv').open() as f:
            rates = list(csv.DictReader(f))
        with (research / 'codex-b' / 'versions' / 'last-funding.csv').open() as f:
            rates.extend(r for r in csv.DictReader(f) if r['venue'] == venue)
        name, cols = ('binance.bin', 10) if venue == 'bn' else ('okx.bin', 9)
        bars = np.fromfile(research / name, '<f8').reshape(-1, cols)
        marks = {int(row[0]) + 5 * STEP: row[-1] for row in bars[-25_920:]}
    else:
        with (onset / 'inputs' / f'{venue}-funding.csv').open() as f:
            rates = list(csv.DictReader(f))
        marks = {}
    charges = {}
    missing = set()
    for r in rates:
        stamp = int(r.get('ts_ms', r.get('t')))
        at = round(stamp / SLOT) * SLOT
        if at < start or at > last:
            continue
        assert abs(stamp - at) <= 1000 and at not in charges
        if not r['mark']:
            missing.add(at)
            price = D(str(marks[at]))
        else:
            price = D(r['mark'])
        assert price > 0
        charges[at] = D(r['rate']) * price
    assert sorted(charges) == list(range(-(-start // SLOT) * SLOT, last + 1, SLOT))
    return charges, missing


def pnl(entry, end, side, settlement, slip, fee):
    # One BTC. Each buy spends cash at the ask, each sell receives it at the bid.
    buy, sell = (entry, end) if side == 1 else (end, entry)
    spend = buy * (10000 + slip) * (10000 + fee) / 100_000_000
    receive = sell * (10000 - slip) * (10000 - fee) / 100_000_000
    return (receive - spend - side * settlement) * 10000 / entry


def check(onset, venue, period):
    first, cents = load(onset, period, venue)
    start = first * STEP
    prices = {start + i * STEP: D(c) / 100 for i, c in enumerate(cents)}
    charges, missing = funding(onset, venue, period, start, max(prices))
    stats, errors = Counter(), Counter()
    seen = set()
    with gzip.open(onset / 'results' / 'alerts.csv.gz', 'rt') as f:
        for r in csv.DictReader(f):
            if (r['venue'], r['period']) != (venue, period):
                continue
            key = r['method'], int(r['t']), int(r['delay'])
            assert key not in seen and key[1] % (5 * STEP) == 0 and key[2] in (2, 5)
            seen.add(key)
            now = key[1] + key[2] * STEP
            side = int(r['side'])
            assert side in (-1, 1) and now == int(r['arrival'])
            entry = prices[now]
            assert entry == D(r['entry'])
            for h in (30, 60):
                expiry = now + h * STEP
                end = prices[expiry]
                assert end == D(r[f'end{h}'])
                # The last settlement no later than expiry. The holding period is under 8h.
                at = expiry - expiry % SLOT
                charge = charges[at] if at > now else D(0)
                stats['funded'] += int(at > now)
                stats['fallback'] += int(at > now and at in missing)
                stats['opened_at_slot'] += int(now % SLOT == 0)
                stats['ended_at_slot'] += int(at == expiry)
                gross = side * (end-entry) * 10000 / entry
                reported = D(r[f'gross{h}'])
                assert reported.compare(D(0)) == gross.compare(D(0))
                stats[f'correct{h}'] += int(gross > 0)
                stats[f'ties{h}'] += int(gross == 0)
                expected = {'gross': gross, 'fund': charge * 10000 / entry,
                            'net': pnl(entry, end, side, charge, 2, 5),
                            'stress': pnl(entry, end, side, charge, 5, 10)}
                for field, value in expected.items():
                    delta = abs(D(r[f'{field}{h}']) - value)
                    assert delta <= D('1e-8') + abs(value)*D('5e-10'), (key, field, delta)
                    errors[field] = max(errors[field], delta)
    assert seen
    return dict(period=period, venue=venue, alerts=len(seen), **stats,
                **{f'max_{k}_bp_error': f'{v:.8E}' for k, v in errors.items()})


def main():
    if not __debug__:
        raise RuntimeError('This audit requires assertions')
    parser = ArgumentParser()
    parser.add_argument('--onset', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    onset = args.onset.resolve()
    results = [check(onset, venue, period) for period in ('90d', 'recent')
               for venue in ('bn', 'okx')]
    with gzip.open(onset / 'results' / 'alerts.csv.gz', 'rt') as f:
        assert sum(1 for _ in csv.DictReader(f)) == sum(r['alerts'] for r in results)
    import sys
    out = csv.DictWriter(sys.stdout, fieldnames=list(results[0]), lineterminator='\n')
    out.writeheader()
    out.writerows(results)


if __name__ == '__main__':
    main()
