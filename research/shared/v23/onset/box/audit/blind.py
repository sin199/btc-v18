"""Independent +5 minute B13 bar-by-bar check with integer price comparisons."""
from argparse import ArgumentParser
from collections import defaultdict, namedtuple
import csv
from decimal import Decimal
import gzip
from pathlib import Path

import numpy as np


STEP = 300000
Bar = namedtuple('Bar', 'high low close')


def cents(value):
    raw = Decimal(str(value)) * 100
    assert raw > 0 and raw == int(raw)
    return int(raw)


def load(box, venue):
    src = box.parents[3]
    path, width = ('binance.bin', 10) if venue == 'bn' else ('okx.bin', 9)
    data = np.fromfile(src / path, '<f8').reshape(-1, width)
    tape = {}
    for rec in data[-(90 * 288 + 27):]:
        tape[int(rec[0]) + STEP] = Bar(*map(cents, rec[2:5]))
    with gzip.open(box.parents[1] / 'd8' / 'flow' / 'inputs' / f'{venue}.csv.gz', 'rt') as f:
        for rec in csv.DictReader(f):
            t = int(rec['t'])
            assert t not in tape
            tape[t] = Bar(cents(rec['high']), cents(rec['low']), cents(rec['close']))
    assert all(b.low <= b.close <= b.high for b in tape.values())
    assert (max(tape) - min(tape)) == (len(tape) - 1) * STEP
    return tape


def breach(b, lo, hi):
    if b.high > hi and b.low < lo:
        return 2
    if b.high > hi:
        return 1
    return -1 if b.low < lo else 0


def label(path, side, lo, hi):
    # path[0] is the delay bar. Subsequent bars start at the simulated arrival.
    if breach(path[0], lo, hi):
        return dict(state='expired', first=0, lead=-1, strict=0, correct30=0)
    px = path[0].close
    correct = int(side * (path[6].close - px) > 0)
    first = 0
    lead = -1
    for i, b in enumerate(path[1:25]):
        first = breach(b, lo, hi)
        if first:
            lead = 5 * i
            break
    for i, b in enumerate(path[1:37]):
        loss = px - b.low if side == 1 else b.high - px
        gain = b.high - px if side == 1 else px - b.low
        if 200 * loss >= px:
            state = 'stop'
            break
        if 100 * gain >= px:
            state = 'target'
            break
    else:
        state = 'timeout'
    strict = int(state == 'target' and first == side and 5 <= lead <= 5 * i)
    return dict(state=state, first=first, lead=lead, strict=strict, correct30=correct)


def check(box, source):
    markets = {venue: load(box, venue) for venue in ('bn', 'okx')}
    clocks = defaultdict(list)
    with source.open() as f:
        for row in csv.DictReader(f):
            period, venue, method = (row[key] for key in ('period', 'venue', 'method'))
            t, side = int(row['t']), int(row['side'])
            assert t % (3 * STEP) == 0 and side in (-1, 1)
            clocks[period, venue, method].append(t)
            bars = markets[venue]
            prior = [bars[t - i * STEP] for i in range(3, 27)]
            lo = min(b.low for b in prior)
            hi = max(b.high for b in prior)
            assert (lo, hi) == (cents(row['lo']), cents(row['hi']))
            assert 4 * (lo + hi) <= 2000 * (hi - lo) <= 25 * (lo + hi)
            assert all(not breach(bars[t - i * STEP], lo, hi) for i in range(3))
            assert (hi - lo) <= 10 * (bars[t].close - lo) <= 9 * (hi - lo)
            path = [bars[t + j * STEP] for j in range(1, 38)]
            yield dict(period=period, venue=venue, method=method, t=t,
                       **label(path, side, lo, hi))
    for stamps in clocks.values():
        times = sorted(stamps)
        assert all(b - a >= 39 * STEP for a, b in zip(times, times[1:]))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required for this audit')
    parser = ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--box', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    rows = list(check(args.box.resolve(), args.source))
    with args.out.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
