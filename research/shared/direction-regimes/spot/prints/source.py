"""Official public archive fingerprints. No network endpoints other than Binance Vision."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import csv
import re
import subprocess
import sys

from spot.source import stamps, require, DAY

PATH = Path(__file__).parent
PERP = 'https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/'
CASH = 'https://data.binance.vision/data/spot/daily/aggTrades/BTCUSDT/'
SPAN = 2170


def partitions():
    by_day = defaultdict(list)
    chosen = set()
    for t in stamps():
        date = datetime.fromtimestamp(t // 1000, timezone.utc)
        key = date.strftime('%Y-%m')
        if key not in chosen:
            offset = t % DAY // 1000
            by_day['spot', date.date().isoformat()].append((t, offset, offset+90, 0))
            chosen.add(key)
        done = 0
        while done < SPAN:
            epoch = t // 1000 + done
            day = datetime.fromtimestamp(epoch, timezone.utc).date().isoformat()
            start = epoch % 86400
            size = min(SPAN - done, 86400 - start)
            by_day['perp', day].append((t, start, start + size, done))
            done += size
    require(len(chosen) == 36 and len(by_day) == 628, 'missing alert dates')
    return dict(sorted(by_day.items()))


def link(kind, day):
    require(kind in ('spot', 'perp') and re.fullmatch('20[0-9]{2}-[0-9]{2}-[0-9]{2}', day)
            and '2023-12-01' <= day < '2026-12-01', day)
    return (CASH+'BTCUSDT-aggTrades-' if kind == 'spot' else PERP+'BTCUSDT-trades-') + day + '.zip'


def request(url, target):
    require(url.startswith((PERP, CASH)) and '..' not in url, 'URL mismatch')
    cmd = ['curl', '--silent', '--show-error', '--proto', '=https', '--location', '--max-time', '230',
           '--retry', '3', '--retry-delay', '1', '--retry-connrefused', '--write-out', '%{http_code}',
           '-o', str(target), url]
    status = subprocess.check_output(cmd).decode()
    require(status in ('200', '404'), (url, status))
    return status == '200'


def digest(cache, key):
    kind, day = key
    url = link(kind, day)
    name = url.split('/')[-1]
    path = cache / (name + '.CHECKSUM')
    if not path.exists():
        temp = path.with_suffix('.tmp')
        if not request(url + '.CHECKSUM', temp):
            temp.unlink(missing_ok=True)
            return [kind, day, 'missing', url, '']
        temp.replace(path)
    code, other = path.read_text().split()
    require(re.fullmatch('[0-9a-f]{64}', code) and other.lstrip('*') == name, name)
    return [kind, day, 'ok', url, code]


def download(cache, row):
    kind, day, status, url, expected = row
    require(status == 'ok' and url == link(kind, day), day)
    path = cache / url.split('/')[-1]
    if not path.exists():
        tmp = path.with_suffix('.partial')
        require(request(url, tmp), ('missing', day))
        tmp.replace(path)
    h = sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(2**20), b''):
            h.update(block)
    require(h.hexdigest() == expected, ('wrong hash', path.name))
    return path


def run(cache, out):
    cache.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = []
        for i, row in enumerate(pool.map(lambda key: digest(cache, key), partitions()), 1):
            rows.append(row)
            if i % 100 == 0:
                print(i, 'verified', flush=True)
    with out.open('x', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['kind', 'date', 'status', 'url', 'sha256'])
        w.writerows(rows)
    print('fingerprints', sum(r[2] == 'ok' for r in rows), '/', len(rows))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
