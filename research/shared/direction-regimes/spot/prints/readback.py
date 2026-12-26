"""Independent decoder for each month's first spot and UM evidence day. No C++ or fit imports."""
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import io
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
ROOT_URL = 'https://data.binance.vision/data/'


def schedule():
    alerts = pd.read_csv(BASE/'locked/calls.csv.gz')
    ms = alerts.t[(alerts.G_act == 1) & (alerts.t >= 1701388800000)].to_list()
    assert len(ms) == 980
    groups, monthly = {}, {}
    for t in ms:
        d = str(datetime.fromtimestamp(t/1000, timezone.utc).date())
        monthly.setdefault(d[:7], (d, t))
        start = t // 1000
        until = start + 2170
        while start < until:
            end = min((start//86400+1)*86400, until)
            key = str(datetime.fromtimestamp(start, timezone.utc).date())
            groups.setdefault(('perp', key), []).append((start, end, t))
            start = end
    for d, t in monthly.values():
        groups['spot', d] = [(t//1000, t//1000+90, t)]
    assert len(monthly) == 36 and len(groups) == 628
    return dict(sorted(groups.items())), monthly


def public_file(url):
    assert url.startswith(ROOT_URL) and '..' not in url
    return subprocess.check_output(['curl', '-fsSL', '--proto', '=https', '--max-time', '240',
                                    '--retry', '3', '--retry-delay', '2', url])


def parse(z, cash, blocks, ordinal):
    # Independent sequential scan. Unlike the native implementation, sort every
    # selected second explicitly by (trade time, trade ID) before reducing it.
    grid = {s: [] for lo, hi, _ in blocks for s in range(lo, hi)}
    idx = 5 if cash else 4
    mult = 10**6 if cash and ordinal >= '2025-01-01' else 1000
    vol = 10**8 if cash else 1000
    prior = None
    total = 0
    jumps, reversed_time = 0, 0
    last_ms = 0
    for line in z:
        if not line[:1].isdigit():
            assert not total and line.startswith((b'id,', b'agg_trade_id,'))
            continue
        values = line.rstrip().split(b',')
        ts = int(values[idx])
        token = int(values[0])
        skipped = int(prior is not None and prior+1 != token)
        jumps += skipped
        reversed_time += int(ts < last_ms)
        last_ms = ts
        prior = token
        total += 1
        sec = ts//mult
        if sec in grid:
            active = values[idx+1].lower()
            assert active in (b'true', b'false')
            price = Decimal(values[1].decode())*100
            quantity = Decimal(values[2].decode())*vol
            assert int(price) == price and int(quantity) == quantity
            grid[sec].append((ts, token, int(price), int(quantity), active == b'false', skipped))
    a = np.zeros((len(grid), 14), dtype='<i8')
    for i, slot in enumerate(grid.values()):
        if not slot:
            continue
        slot.sort()
        prices = [v[2] for v in slot]
        first = slot[0]
        buy = [v for v in slot if v[4]]
        sell = [v for v in slot if not v[4]]
        a[i] = [first[0], first[2], max(prices), min(prices), prices[-1],
                sum(v[3] for v in buy), sum(v[3] for v in sell), len(slot), len(buy),
                buy[0][0] if buy else 0, buy[0][2] if buy else 0, sell[0][0] if sell else 0,
                sell[0][2] if sell else 0, sum(v[5] for v in slot)]
    return a, total, jumps, reversed_time


def one(kind, day, source, slots):
    series = 'aggTrades' if kind == 'spot' else 'trades'
    sub = 'spot' if series == 'aggTrades' else 'futures/um'
    url = ROOT_URL + f'{sub}/daily/{series}/BTCUSDT/BTCUSDT-{series}-{day}.zip'
    assert source['url'] == url and source['status'] == 'ok'
    digest, name = public_file(url+'.CHECKSUM').decode().split()
    assert digest == source['sha256'] and name.lstrip('*') == url.split('/')[-1]
    raw = public_file(url)
    assert sha256(raw).hexdigest() == digest
    with ZipFile(io.BytesIO(raw)) as archive:
        with archive.open(name.lstrip('*')[:-3]+'csv') as records:
            a, total, jumps, backward = parse(records, kind == 'spot', slots, day)
    return dict(kind=kind, date=day, bytes=len(raw), total_records=total,
                selected_records=int(a[:, 7].sum()), jump_pairs_day=jumps,
                backward_time=backward, selected_seconds=len(a), array_sha256=sha256(a.tobytes()).hexdigest())


def run(cache, target):
    if not __debug__:
        raise RuntimeError('normal Python required')
    plan, chosen = schedule()
    with (HERE/'archives.csv').open() as f:
        index = {(r['kind'], r['date']): r for r in csv.DictReader(f)}
    assert set(plan) == set(index)
    cache.mkdir(parents=True, exist_ok=True)
    keys = sorted((kind, day) for day, _ in chosen.values() for kind in ['perp', 'spot'])
    with ProcessPoolExecutor(2) as pool:
        jobs = {}
        for key in keys:
            p = cache/('-'.join(key)+'.csv')
            if not p.exists():
                jobs[pool.submit(one, *key, index[key], plan[key])] = p
        errors = []
        for n, job in enumerate(as_completed(jobs), 1):
            try:
                result = job.result()
                pd.DataFrame([result]).to_csv(jobs[job], index=False)
            except Exception as e:
                errors.append((jobs[job].name, repr(e)[:160]))
            if n % 12 == 0:
                print(n, 'audit days parsed', len(errors), 'errors', flush=True)
    assert not errors, errors
    frames = [pd.read_csv(cache/('-'.join(k)+'.csv')) for k in keys]
    replay = pd.concat(frames, ignore_index=True)
    assert len(replay) == 72 and not replay.duplicated(['kind', 'date']).any()
    replay.to_csv(target, mode='x', index=False)


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
