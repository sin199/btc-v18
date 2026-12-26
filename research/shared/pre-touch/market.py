"""Official BTCUSDT public monthly archives. No exchange account or API token."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import io
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
MIN = 60_000
MONTHS = list(map(str, pd.period_range('2021-11', '2026-11', freq='M')))
BASE = 'https://data.binance.vision/data/'
DIR = dict(perp='futures/um/monthly/klines', spot='spot/monthly/klines',
           mark='futures/um/monthly/markPriceKlines', fee='futures/um/monthly/fundingRate')
COLS = ['t', 'open', 'high', 'low', 'close', 'volume', 'quote', 'buy', 'buy_quote']


def utc(day):
    return pd.Timestamp(day, tz='UTC').value // 1_000_000


START = utc('2021-11-01')
STOP = utc('2026-12-01')
SPLITS = {'fit': (utc('2021-12-01'), utc('2023-05-31')),
          'cal': (utc('2023-06-01'), utc('2023-11-30')),
          'test': (utc('2023-12-01'), STOP)}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fetch(url):
    return subprocess.check_output(['curl', '-fsSL', '--max-time', '60', '--retry', '3',
                                    '--retry-delay', '1', url])


def address(tag, month):
    sub = 'fundingRate-' if tag == 'fee' else '1m-'
    prefix = BASE + DIR[tag] + '/BTCUSDT/' + ('' if tag == 'fee' else '1m/')
    return prefix + 'BTCUSDT-' + sub + month + '.zip'


def download(folder, tag, month, pinned=None):
    url = address(tag, month)
    name = url.split('/')[-1]
    path = folder / (tag + '-' + month + '.zip')
    if pinned is None:
        check = path.with_suffix('.zip.CHECKSUM')
        if not check.is_file():
            check.write_bytes(fetch(url + '.CHECKSUM'))
        digest, file = check.read_text().split()
        assert name == file.lstrip('*')
    else:
        assert pinned['url'] == url
        digest = pinned['sha256']
    if not path.is_file():
        blob = fetch(url)
        assert sha(blob) == digest, url
        part = path.with_suffix('.partial')
        part.write_bytes(blob)
        part.replace(path)
    assert sha(path.read_bytes()) == digest, path
    return path, digest


def collect(folder):
    folder.mkdir(parents=True, exist_ok=True)
    bad = []
    with ThreadPoolExecutor(5) as pool:
        jobs = {pool.submit(download, folder, tag, m): (tag, m) for tag in DIR for m in MONTHS}
        for n, job in enumerate(as_completed(jobs), 1):
            try:
                job.result()
            except Exception as e:
                print(jobs[job], str(e)[:200], flush=True)
                bad.append(jobs[job])
            if n % 20 == 0 or n == len(jobs):
                print(n, 'of', len(jobs), 'processed', flush=True)
    if bad:
        raise RuntimeError(bad)


def unpack(path, tag, month):
    stamp = pd.Timestamp(month + '-01', tz='UTC')
    start, stop = (x.value // 1_000_000 for x in (stamp, stamp + pd.offsets.MonthBegin()))
    grid = np.arange(start, stop, MIN * (480 if tag == 'fee' else 1))
    with ZipFile(path) as z:
        name = address(tag, month).split('/')[-1][:-4] + '.csv'
        assert z.namelist() == [name]
        data = z.read(name)
    skip = int(not data[:1].isdigit())
    df = pd.read_csv(io.BytesIO(data), header=None, skiprows=skip, float_precision='round_trip')
    assert np.isfinite(df.to_numpy()).all() and df[0].is_monotonic_increasing and df[0].is_unique
    times = df[0].to_numpy('int64')
    scale = 1000 if times[0] >= 10**15 else 1
    assert scale == 1 or tag == 'spot'
    assert (times % scale == 0).all()
    times = times // scale
    zero = 0
    partial = 0
    if tag == 'fee':
        assert (df[1] == 8).all() and df[2].abs().max() < 1
        at = (times + MIN * 240) // (MIN * 480) * (MIN * 480)
        assert np.max(abs(at - times)) <= 1000
        values = df[[2]]
    else:
        early = df[6].values + 1 < (times + MIN) * scale
        partial = int(early.sum())
        assert (df[6].values >= times*scale).all() and (df[6].values < (times+MIN)*scale).all()
        assert not partial or tag == 'spot'
        assert df[3].min() > 0 and (df[3] <= df[[1, 4]].min(axis=1)).all()
        assert (df[2] >= df[[1, 4]].max(axis=1)).all()
        at = times
        if tag == 'mark':
            values = df[[4]]
        else:
            assert (df[9] >= 0).all() and (df[9] <= df[5]).all()
            assert (df[10] >= 0).all() and (df[10] <= df[7]).all()
            assert ((df[5] > 0) == (df[7] > 0)).all()
            zero = int((df[5] == 0).sum())
            values = df[[1, 2, 3, 4, 5, 7, 9, 10]]
    i = np.searchsorted(grid, at)
    assert np.array_equal(grid[i], at) and (np.diff(i) > 0).all()
    a = np.full((len(grid), values.shape[1]+1), np.nan, dtype='<f8')
    a[:, 0] = grid
    a[i, 1:] = values.to_numpy()
    if partial:
        a[i[early], 1:] = np.nan
    meta = dict(rows=len(i), absent=len(a)-len(i), zero=zero, partial=partial, scale=scale,
                normalized=sha(a.tobytes()))
    return a, meta


def index(cache, target):
    """Emit an index from independently checksummed external ZIPs and reusable arrays."""
    lines = []
    for kind in DIR:
        for m in MONTHS:
            path, code = download(cache, kind, m)
            arr, stats = unpack(path, kind, m)
            np.save(path.with_suffix('.npy'), arr, allow_pickle=False)
            lines.append(dict(tag=kind, month=m, url=address(kind, m), sha256=code, **stats))
        print(kind, 'ready', flush=True)
    frame = pd.DataFrame(lines)
    frame.to_csv(target, index=False, mode='x')
    print(frame.groupby('tag')[['rows', 'absent', 'zero']].sum())


def read(cache, kind, until=STOP):
    """Read only pinned months and truncate at the requested exclusive data boundary."""
    with (ROOT/'sources.csv').open() as f:
        records = [r for r in csv.DictReader(f) if r['tag'] == kind]
    assert [r['month'] for r in records] == MONTHS
    parts = []
    for rec in records:
        m = rec['month']
        if utc(m + '-01') >= until:
            break
        path = cache / f'{kind}-{m}.npy'
        if not path.exists():
            zip_path, code = download(cache, kind, m, rec)
            arr, meta = unpack(zip_path, kind, m)
            assert all(str(v) == rec[k] for k, v in meta.items())
            np.save(path, arr, allow_pickle=False)
        arr = np.load(path, allow_pickle=False)
        assert sha(arr.tobytes()) == rec['normalized'], path
        parts.append(arr)
    data = np.concatenate(parts)
    step = (480 if kind == 'fee' else 1) * MIN
    data = data[:np.searchsorted(data[:, 0], until)]
    assert np.array_equal(data[:, 0], np.arange(START, until, step))
    return data


if __name__ == '__main__':
    assert __debug__
    action = sys.argv[1]
    loc = Path(sys.argv[2])
    if action == 'fetch':
        collect(loc)
    elif action == 'index':
        index(loc, Path(sys.argv[3]))
    else:
        raise ValueError(action)
