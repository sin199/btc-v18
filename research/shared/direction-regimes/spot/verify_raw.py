"""Independent audit. Byte-level archives and integer price paths, no candidate imports."""
from collections import defaultdict
import csv
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import io
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
M = 60_000
CUT = int(datetime(2024, 11, 30, tzinfo=timezone.utc).timestamp()*1000)
START = int(datetime(2023, 12, 1, tzinfo=timezone.utc).timestamp()*1000)
END = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()*1000)
TEST = CUT + 1440*M
CYCLE = M*480


def integer(text, mult):
    v = Decimal(text.decode())*mult
    assert int(v) == v
    return int(v)


def plain(path, digest):
    assert sha256(path.read_bytes()).hexdigest() == digest
    with ZipFile(path) as z:
        name, = z.namelist()
        return z.read(name)


def cash_reference(cache, alert_times):
    """Locate the UTC prefix in the uncompressed bytes. No float parser and no row offsets."""
    ref = pd.read_csv(HERE/'features/cash.csv').set_index('t')
    by_day = defaultdict(list)
    for t in alert_times:
        by_day[datetime.fromtimestamp(t/1000, timezone.utc).strftime('%Y-%m-%d')].append(int(t))
    result = {}
    with (HERE/'archives.csv').open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(by_day) == 590
    for row in rows:
        path = cache / row['url'].split('/')[-1]
        assert row['status'] == 'ok'
        assert path.with_suffix('.zip.CHECKSUM').read_text().split()[0] == row['sha256']
        raw = plain(path, row['sha256'])
        mult = 1000 if len(raw.partition(b',')[0]) == 16 else 1
        for t in by_day[row['day']]:
            prefix = str(t*mult).encode() + b','
            at = 0 if raw.startswith(prefix) else raw.find(b'\n' + prefix) + 1
            assert raw.startswith(prefix, at)
            vols = [[], []]
            for n in range(90):
                pos = raw.index(b'\n', at)
                text = raw[at:pos].strip().split(b',')
                at = pos+1
                assert int(text[0]) == (t+n*1000)*mult == int(text[6])+1-1000*mult
                total, bought = [integer(text[j], 10**8) for j in (5, 9)]
                assert total >= bought >= 0 and (total > 0) == (int(text[8]) > 0)
                if total:
                    prices = [integer(text[j], 100) for j in (1, 2, 3, 4)]
                    vols[int(n >= 60)].append((n, *prices, bought, total-bought))
            left, right = vols
            assert left and right
            estimate = (left[0][1], max(r[2] for r in left), min(r[3] for r in left),
                        left[-1][4], right[-1][4],
                        *(sum(r[j] for r in part) for part in vols for j in (5, 6)),
                        len(left), len(right), 59-left[-1][0], 89-right[-1][0])
            assert tuple(ref.loc[t].iloc[:-2]) == estimate
            assert ref.at[t, 'status'] == 'ok' and ref.at[t, 'match'] == 1
            result[t] = estimate
    assert sorted(result) == list(alert_times)
    return result


def second_paths(cache, times):
    """Reassemble original aggregate seconds independently by timestamp, including midnight."""
    source = pd.read_csv(ROOT/'tape/sources.csv').set_index('day')
    old = pd.read_csv(ROOT/'tape/locked/archives.csv').set_index('day')
    t = np.asarray(times)
    all_sec = (t[:, None]//1000 + np.arange(2160)).ravel()
    paths = np.zeros((len(all_sec), 8), dtype='<i8')
    count = 0
    for day, row in old.iterrows():
        a = np.load(cache/(day+'.npy'), allow_pickle=False)
        assert sha256(a.tobytes()).hexdigest() == row.seconds_sha256
        assert source.at[day, 'sha256'] == row.sha256 and row.status == 'ok'
        first = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
        k, l = np.searchsorted(all_sec, [first, first+86400])
        assert len(a) == l-k and row.prints == a[:, 7].sum()
        paths[k:l] = a
        count += l-k
    assert count == len(all_sec) and (paths >= 0).all()
    active = paths[:, 7] > 0
    np.testing.assert_array_equal(paths[active, 0]//1000, all_sec[active])
    return paths.reshape(len(t), 2160, 8)


def minute_inputs(cache, g):
    """Official ZIPs only. Retain every perpetual minute needed for independent event labels."""
    a = pd.read_csv(HERE/'features/minute.csv').set_index('t')
    b = pd.read_csv(HERE/'features/targets60.csv').set_index('t')
    assert list(a.index) == list(g.index) and g.equals(a[['G', 'G_act']])
    assert list(b.index) == list(g.index[g.index < CUT])
    order = set(a.index)
    alerts = set(pd.read_csv(ROOT/'tape/locked/inputs.csv').t)
    marks_needed = {((t//CYCLE)+1)*CYCLE - M for t in alerts if t%CYCLE >= CYCLE - 30*M}
    bars = np.zeros(((END-START)//M, 5), dtype=np.int64)
    source = pd.read_csv(ROOT/'sources.csv')
    cash, um, mark, fees = {}, {}, {}, {}
    for row in source.itertuples():
        if row.month < '2023-12' or row.tag not in ('spot', 'perp', 'mark', 'fee'):
            continue
        path = cache/(row.tag+'-'+row.month+'.zip')
        raw = plain(path, row.sha256)
        if row.tag == 'perp':
            table = pd.read_csv(io.BytesIO(raw), usecols=[0, 1, 2, 3, 4, 5], header=0)
            ms = table.iloc[:, 0].values
            ohlc = np.rint(table.iloc[:, 1:5].values*100).astype('int64')
            assert (ms%M == 0).all() and (np.diff(ms) > 0).all()
            bars[(ms-START)//M] = np.c_[ohlc, (table.iloc[:, 5] > 0).astype('int64')]
        for line in raw.splitlines():
            token = line.partition(b',')[0]
            if not token.isdigit():
                continue
            ms = int(token)//(1000 if len(token) == 16 else 1)
            if row.tag == 'fee':
                settle = ((ms+CYCLE//2)//CYCLE)*CYCLE
                assert abs(settle-ms) <= 1000
                fees[settle] = Decimal(line.split(b',')[2].decode())
            elif row.tag == 'mark':
                if ms in marks_needed:
                    mark[ms+M] = Decimal(line.split(b',')[4].decode())
            elif ms in order:
                cols = line.split(b',')
                q, active = (integer(cols[j], 10**8) for j in (5, 9))
                price = [integer(v, 100) for v in cols[1:5]]
                assert q >= active >= 0 and q > 0
                record = (*price, active, q-active)
                (cash if row.tag == 'spot' else um)[ms] = record
    assert set(um) == set(cash) == order
    assert set(mark) == {t+M for t in marks_needed} and set(mark) <= set(fees)
    stream = [um[t] + cash[t] for t in a.index]
    np.testing.assert_array_equal(a.iloc[:, 2:].values, stream)
    i = (b.index.to_numpy()-START)//M
    j = i[:, None] + np.array([2, 5, 32, 35])
    assert bars[j, 4].all() and (j.max()+1)*M+START <= CUT
    np.testing.assert_array_equal(b.values, bars[j, 0])
    return bars, {t: mark[t]*fees[t] for t in mark}, stream, bars[j, 0]


def find_waves(bars):
    count = len(bars)
    k = np.arange(0, count-30, 5)
    op = bars[k, 0]
    hit = np.full(len(k), -1)
    side = np.zeros(len(k), int)
    complete = bars[k+30, 4].copy().astype(bool)
    for offset in range(30):
        end = bars[k+offset]
        complete &= end[:, 4].astype(bool)
        up = end[:, 1]*500 >= op*501
        down = end[:, 2]*500 <= op*499
        change = (hit < 0) & (up | down)
        hit[change] = offset
        side[change] = up[change].astype(int) - down[change].astype(int)
    keep = complete & (hit >= 5) & (500*side*(bars[k+30, 0]-op) >= op)
    candidates = sorted(zip((k+hit)[keep], k[keep], side[keep]))
    row = []
    prior = -60
    for j, i, sign in candidates:
        if j >= prior+60:
            prior = int(j)
            row.append((START+M*i, sign, START+M*j))
    result = pd.DataFrame(row, columns=['anchor', 'side', 'touch'])
    pd.testing.assert_frame_equal(result, pd.read_csv(ROOT/'observed/primary_waves.csv.gz'))
    return result.loc[result.touch >= TEST].reset_index(drop=True)


def path_prices(t, a, previous, funding, lag):
    """Find the first public price and barrier from the second cache, with rational cost input."""
    def at(start):
        first = next(row for row in a[start:start+10] if row[7])
        return int(first[0]), int(first[1])
    def first(start, stop, anchor):
        series = a[start:stop]
        cross = np.where((series[:, 7] > 0) & ((series[:, 2]*500 >= anchor*501) |
                                              (series[:, 3]*500 <= anchor*499)))[0]
        if not len(cross):
            return -1, 0
        j = int(cross[0])
        return j, int(series[j, 2]*500 >= anchor*501)-int(series[j, 3]*500 <= anchor*499)
    ms, x = at(lag)
    end_ms, y = at(lag+1800)
    pre, _ = first(0, lag, previous)
    delta, side = first(lag, lag+1800, x)
    event = (ms//CYCLE+1)*CYCLE
    cost = funding[event]*1000000/x if event <= end_ms else Decimal('0')
    return [t, lag, x, y, ms, end_ms, ms-t-lag*1000, end_ms-t-(lag+1800)*1000,
            1, 1, pre, delta, side, int(event <= end_ms), float(cost)]


def verify_paths(a, times, bars, funding):
    pinned = pd.read_csv(ROOT/'tape/results/quotes.csv.gz')
    prior = bars[(times-START)//M-1, 3]
    rows = [path_prices(int(t), a[i], prior[i], funding, lag)
            for lag in [120, 150, 300, 330] for i, t in enumerate(times)]
    frame = pd.DataFrame(rows, columns=pinned.columns)
    pd.testing.assert_frame_equal(frame, pinned, check_exact=False, rtol=1.e-10, atol=1.e-10)
    return frame, prior
