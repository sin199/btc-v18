"""Download only public Binance futures archives. Normal replay is offline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
from pathlib import Path
import subprocess
from zipfile import ZipFile

from market21 import T, BAR_MS, MINUTE, market, np, pd, signals, windows

BASE = 'https://data.binance.vision/data/futures/um'


def get(url):
    return subprocess.check_output(['curl', '--retry', '2', '--max-time', '60', '-fsSL', url])


def extract(task):
    label, times = task
    name = 'BTCUSDT-1m-' + label
    period = 'daily' if len(label) == 10 else 'monthly'
    url = f'{BASE}/{period}/klines/BTCUSDT/1m/{name}.zip'
    checksum = get(url + '.CHECKSUM').decode().split()[0]
    raw = get(url)
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise ValueError(f'Unexpected checksum for {url}')
    with ZipFile(BytesIO(raw)) as archive:
        data = pd.read_csv(archive.open(name + '.csv'), usecols=list(range(6)))
    data.columns = ['t', 'o', 'h', 'l', 'c', 'v']
    assert data.t.is_unique and data.t.is_monotonic_increasing
    selected = data.set_index('t').loc[times].reset_index()
    return selected, dict(url=url, sha256=checksum, total=len(data), used=len(times))


def collect(folder):
    if folder.exists():
        raise FileExistsError(folder)
    rows = signals().query("venue == 'bn'")
    times = (T + windows(rows)[:, None] * BAR_MS + np.arange(5) * MINUTE).ravel()
    dates = pd.to_datetime(times, unit='ms', utc=True)
    labels = np.where(dates.month == 12, dates.strftime('%Y-%m-%d'), dates.strftime('%Y-%m'))
    tasks = [(day, times[labels == day]) for day in np.unique(labels)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        frames, sources = zip(*pool.map(extract, tasks))
    folder.mkdir(parents=True)
    pd.concat(frames).to_csv(folder / 'bn-minutes.csv.gz', index=False,
                             compression=dict(method='gzip', mtime=0))
    pd.DataFrame(sources).to_csv(folder / 'sources.csv', index=False)
    print(market('bn', rows, folder)[-1].minute_ok.value_counts())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    collect(parser.parse_args().output.resolve())
