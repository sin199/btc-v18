"""Independent O12 timing audit using anonymized five-minute warnings."""
from argparse import ArgumentParser
import csv
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import numpy as np
import pandas as pd


def turns(prices):
    """Yield relative minute offsets (start, threshold, direction) in order."""
    i = 10
    while i + 55 < len(prices):
        p = prices[i]
        prev = prices[i - 10:i]
        if p < min(prev):
            sign = 1
        elif p > max(prev):
            sign = -1
        else:
            i += 1
            continue
        for j in range(i + 1, i + 46):
            diff = sign * (prices[j] - p)
            if diff < 0:
                break
            if diff * 200 >= p:
                if sign * (prices[j + 10] - p) * 2000 >= 7 * p:
                    yield i, j, sign
                    i = j + 10
                break
        i += 1


def evaluate(events, warnings, delay):
    """Assign oldest eligible warning, then check remaining warnings for follows."""
    available = 0
    consumed = set()
    late = set()
    up = down = 0
    leads = []
    for start, threshold, side in events:
        late.update(range(start, threshold))
        while available < len(warnings) and warnings[available][0] + delay < start - 25:
            available += 1
        if available >= len(warnings):
            continue
        t, prediction = warnings[available]
        lead = start - t - delay
        if lead < 5:
            continue
        consumed.add(available)
        available += 1
        if side == prediction:
            leads.append(lead)
            up += int(side == 1)
            down += int(side == -1)
    follow = sum(k not in consumed and t + delay in late
                 for k, (t, _) in enumerate(warnings))
    return dict(events=len(events), alerts=len(warnings), hits=len(leads),
                wrong=len(consumed) - len(leads), miss=len(events) - len(consumed),
                follow=follow, up_hits=up, down_hits=down,
                lead_median=median(leads) if leads else '')


def load(onset, period, venue):
    """Read original closes, compute integer cents, and return first UTC minute."""
    if period == '90d':
        base = onset.parents[2]
        with np.load(base / ('minute.npz' if venue == 'bn' else 'okx-minute.npz')) as f:
            c = f['c'][-25920:] if venue == 'bn' else f['a'][-25920:, :, 6]
        assert c.shape == (25920, 5)
        c = c.ravel()
        first = int(datetime(2026, 9, 17, 0, 1, tzinfo=timezone.utc).timestamp()) // 60
    else:
        frame = pd.read_csv(onset / 'inputs' / f'{venue}-1m.csv.gz')
        assert period == 'recent' and frame.t.iloc[0] % 60000 == 0
        assert frame.t.diff().iloc[1:].eq(60000).all()
        first = int(frame.t.iloc[0]) // 60000
        c = frame.close.to_numpy()
    assert (np.isfinite(c) & (c > 0)).all()
    return first, np.rint(c * 100).astype('int64').tolist()


def audit(onset, source):
    data = pd.read_csv(source, dtype={'method': str}, keep_default_na=False)
    assert set(data) == {'period', 'venue', 'method', 't', 'side'}
    assert data.side.isin([0, 1, -1]).all() and (data.t % 300000 == 0).all()
    for (period, venue), group in data.groupby(['period', 'venue']):
        assert venue in ('bn', 'okx')
        origin, prices = load(onset, period, venue)
        intervals = list(turns(prices))
        for method, series in group.groupby('method'):
            seq = series.sort_values('t')
            ticks = seq.t // 60000 - origin
            assert ticks.diff().iloc[1:].eq(5).all()
            first, last = int(ticks.iloc[0]), int(ticks.iloc[-1])
            assert first >= 0 and last + 7 + 55 < len(prices)
            events = [x for x in intervals if first + 30 <= x[0] <= last + 7]
            warnings = [(int(t), int(s)) for t, s in zip(ticks, seq.side) if s]
            for delay in (2, 5):
                yield dict(period=period, venue=venue, method=method, delay=delay,
                           **evaluate(events, warnings, delay))


def main():
    parser = ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--onset', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    records = list(audit(args.onset.resolve(), args.source))
    with args.out.open('w', newline='') as fp:
        writer = csv.DictWriter(fp, fieldnames=list(records[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(records)


if __name__ == '__main__':
    main()
