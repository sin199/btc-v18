"""Independent raw trade receipt references. Load only after the forecast lock."""
from pathlib import Path
from hashlib import sha256
from io import BytesIO
from decimal import Decimal
from zipfile import ZipFile
import csv
import numpy as np
import pandas as pd

from spot.source import HERE, ROOT, require, stamps
from spot.build import minute_sources
from spot.prints.collect import windows
from spot.prints.source import SPAN
from spot.verify_raw import second_paths

SETTLE = 28_800_000
LAGS = [120, 150, 180, 300, 330, 360]


def verify_lock(folder):
    for line in (HERE/'PRINT_LOCK.sha256').read_text().splitlines():
        digest, rel = line.split()
        file = folder/Path(rel).name if '/locked/' in rel else HERE/rel
        require(sha256(file.read_bytes()).hexdigest() == digest, file)


def charge_terms(t, cache):
    settlement = (t//SETTLE+1)*SETTLE
    # All alert anchors lie on half hours. A [d, d+1800] interval with any of
    # the registered d can span a fee boundary only at the next half hour.
    event = (settlement-t == 1800000)
    keys = np.unique(settlement[event])
    terms = {}
    for month, z in minute_sources(cache, ['mark', 'fee']):
        m = z['mark']
        dates = z['fee'][:, 0].astype('int64')
        for k in keys[(keys >= dates[0]) & (keys <= dates[-1])]:
            idx = np.searchsorted(dates, k)
            j = np.searchsorted(m[:, 0], k-60000)
            require(dates[idx] == k and m[j, 0]+60000 == k, (month, k))
            terms[k] = m[j, 1]*z['fee'][idx, 1]
    require(len(terms) == len(keys), 'missing charge source')
    return event, np.array([terms[d] if active else 0. for d, active in zip(settlement, event)])


def next_price(x, d, col):
    """Columns 0/9/11 are first, aggressive buy and aggressive sell timestamps."""
    part = x[:, d:d+10]
    yes = part[:, :, col] > 0
    i = np.arange(len(x))
    first = np.argmax(yes, axis=1)
    any_seen = yes.any(axis=1)
    dt = part[i, first, col]
    price = part[i, first, col+1]
    flag = np.cumsum(part[:, :, 13], axis=1)[i, np.where(any_seen, first, 9)]
    return dt, price, (flag > 0).astype(int)


def barrier(x, ref):
    high = (x[:, :, 2]*500 >= ref[:, None]*501) & (x[:, :, 7] > 0)
    low = (x[:, :, 3]*500 <= ref[:, None]*499) & (x[:, :, 7] > 0)
    cross = high | low
    idx = cross.argmax(axis=1)
    cells = (np.arange(len(idx)), idx)
    found = cross.any(axis=1) & (ref > 0)
    return np.where(found, idx, -1), np.where(found, high[cells]*1 - low[cells]*1, 0)


def quotes(t, x, prev, event, charge):
    rows = []
    for d in LAGS:
        pre = barrier(x[:, :d], prev)[0]
        ms0, p0, jump0 = next_price(x, d, 0)
        ms1, p1, jump1 = next_price(x, d + 1800, 0)
        ok = (p0 > 0) & (p1 > 0)
        hit, sign = barrier(x[:, d:d+1800], p0)
        row = pd.DataFrame(dict(t=t, lag=d, entry=p0, end=p1, entry_ms=ms0, end_ms=ms1,
                                 valid=ok.astype(int), full=ok.astype(int), pre_sec=pre,
                                 hit_sec=hit, side=sign, events=event.astype(int),
                                 carry_bp=np.where(ok, charge*1.e6/np.maximum(p0, 1), np.nan),
                                 funding_usdt=charge, gap_start=jump0, gap_end=jump1,
                                 gap_path=(x[:, :d+1800, 13].sum(axis=1) > 0).astype(int)))
        for label, off in [('start', d), ('finish', d+1800)]:
            for side, col in [('buy', 9), ('sell', 11)]:
                ts, price, jump = next_price(x, off, col)
                name = label+'_'+side
                row[name] = price
                row[name+'_ms'] = ts
                row[name+'_jump'] = jump
                require(np.all((price == 0) | ((ts >= t+1000*off) & (ts < t+1000*off+10000))), name)
        rows.append(row)
    return pd.concat(rows, ignore_index=True)


def match_spot(cache, manifest, seconds_folder):
    """Reconcile actual spot aggregates to 1s OHLC and active volume, month by month."""
    times, x = windows(cache, manifest, 'spot', 90)
    monthly = {}
    with (HERE/'archives.csv').open() as f:
        for r in csv.DictReader(f):
            monthly[r['day']] = r
    out = []
    for t, sec in zip(times, x, strict=True):
        d = pd.Timestamp(t, unit='ms', tz='UTC').strftime('%Y-%m-%d')
        source = monthly[d]
        blob = (seconds_folder / source['url'].split('/')[-1]).read_bytes()
        require(sha256(blob).hexdigest() == source['sha256'], d)
        unit = 1000 if d >= '2025-01-01' else 1
        with ZipFile(BytesIO(blob)) as z:
            b = z.read(z.namelist()[0])
        prefix = str(t*unit).encode()+b','
        first = 0 if b.startswith(prefix) else b.find(b'\n'+prefix) + 1
        require(b.startswith(prefix, first), d)
        source_rows = b[first:first+40000].splitlines()[:90]
        prices = []
        for j, line in enumerate(source_rows):
            col = line.decode().split(',')
            require(int(col[0]) == (t+j*1000)*unit, d)
            active, volume = (int(Decimal(col[i])*10**8) for i in (9, 5))
            prices.append([*(int(Decimal(col[i])*100) if volume else 0 for i in (1, 2, 3, 4)),
                           active, volume-active])
        diff = sec[:, 1:7] - np.asarray(prices)
        out.append(dict(t=t, day=d, prints=sec[:, 7].sum(), seconds=len(diff),
                        changed_seconds=np.any(diff != 0, axis=1).sum(), price_diff=(diff[:, :4] != 0).sum(),
                        buy_diff_satoshi=diff[:, 4].sum(), sell_diff_satoshi=diff[:, 5].sum(),
                        max_volume_delta_satoshi=abs(diff[:, 4:]).max(), jumps=sec[:, 13].sum()))
    return pd.DataFrame(out)


def match_old(t, x, frame, agg_folder):
    old = second_paths(agg_folder, t)
    y = x[:, :2160, :7]
    diff = y != old[:, :, :7]
    match = pd.DataFrame(dict(t=t, n=2160, raw=x[:, :2160, 7].sum(axis=1),
                              aggregated=old[:, :, 7].sum(axis=1),
                              changed=diff.any(axis=2).sum(1), changed_ms=diff[:, :, 0].sum(1),
                              changed_price=diff[:, :, 1:5].any(2).sum(1),
                              changed_volume=diff[:, :, 5:].any(2).sum(1),
                              front_changed=diff[:, :90].any(axis=2).sum(1),
                              front_jumps=x[:, :90, 13].sum(1), jumps=x[:, :2160, 13].sum(1)))
    for k, j in [('buy', 5), ('sell', 6)]:
        for span, cut in [('60', slice(0, 60)), ('30', slice(60, 90))]:
            match[k+span+'_delta'] = (y[:, cut, j] - old[:, cut, j]).sum(1)
    archived = pd.read_csv(ROOT/'tape/results/quotes.csv.gz')
    rows = []
    for d in (120, 150, 300, 330):
        a = archived[archived.lag == d].reset_index(drop=True)
        b = frame[frame.lag == d].reset_index(drop=True)
        require(np.array_equal(t, a.t) and np.array_equal(t, b.t), 'key mismatch')
        changes = pd.DataFrame(dict(t=t, lag=d, old_valid=a.valid, new_valid=b.valid,
                                    gap_start=b.gap_start, gap_end=b.gap_end))
        for c in ['entry', 'end', 'entry_ms', 'end_ms', 'hit_sec', 'side', 'pre_sec']:
            changes[c+'_change'] = b[c] - a[c]
        changes['before'] = np.sign(a.end-a.entry)*a.valid
        changes['after'] = np.sign(b.end-b.entry)*b.valid
        rows.append(changes)
    return match, pd.concat(rows, ignore_index=True)


def calculate(cache, manifest, inputs, agg_folder, daily, minute):
    t, x = windows(cache, manifest, 'perp', SPAN)
    require(t == stamps() == inputs.t.tolist(), 'original and registered clocks disagree')
    t = np.asarray(t)
    event, charge = charge_terms(t, minute)
    frame = quotes(t, x, inputs.previous.values, event, charge)
    sec, shifts = match_old(t, x, frame, agg_folder)
    cash = match_spot(cache, manifest, daily)
    return dict(quote=frame, compare_seconds=sec, compare_quotes=shifts, spot_check=cash)
