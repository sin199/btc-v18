"""Collect the older OKX BTC-USDT-SWAP extension. Never substitutes another market."""
import argparse
import gzip
import hashlib
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

STEP = 300_000
PAGE = 300
END = int(datetime(2025, 12, 16, tzinfo=timezone.utc).timestamp()) * 1000
START = END - 730 * 288 * STEP
BASE = 'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=5m'
HEADER = 't,open,high,low,close,volume\n'


def normalize(rows, end, count):
    if len(rows) != count:
        raise ValueError(f'incomplete price page: {end}, {len(rows)}/{count}')
    for i, row in enumerate(rows, 1):
        stamp = int(row[0])
        if stamp != end-i*STEP or row[8] != '1':
            raise ValueError(f'missing/duplicate/unconfirmed candle: {stamp}, {end}, {i}')
        o, high, low, c, contracts, volume, quote = map(float, row[1:8])
        if not (all(math.isfinite(x) and x > 0 for x in (o, high, low, c, volume, quote))
                and low <= min(o, c) <= max(o, c) <= high
                and low-.01 <= quote / volume <= high+.01
                and math.isclose(contracts*.01, volume, rel_tol=1e-10, abs_tol=1e-8)):
            raise ValueError(f'price or volume inconsistency: {stamp}, {row}')
        yield ','.join([str(stamp+STEP), *row[1:5], row[6]]) + '\n'


def get(end, count):
    url = f'{BASE}&limit={count}&after={end}'
    request = Request(url, headers={'User-Agent': 'BTC-V23-Research/1.0', 'Cache-Control': 'no-cache'})
    for attempt in range(4):
        try:
            with urlopen(request, timeout=12) as res:
                if res.status != 200 or res.geturl() != url:
                    raise ValueError('unexpected response')
                data = json.load(res)
            if data['code'] != '0':
                raise ValueError(f"OKX error {data['code']}")
            return data['data']
        except HTTPError as exc:
            if exc.code < 500 or attempt == 3:
                raise
        except (URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(2**attempt)


def collect(cache, output, offline):
    cache.mkdir(parents=True, exist_ok=True)
    lines = []
    for page, end in enumerate(range(END, START, -PAGE*STEP)):
        count = min((end-START)//STEP, PAGE)
        raw = cache / f'{end}.json'
        if not offline and not raw.exists():
            rows = get(end, count)
            list(normalize(rows, end, count))
            with raw.open('x') as f:
                json.dump(rows, f, separators=(',', ':'))
            time.sleep(.12)
        lines.extend(normalize(json.loads(raw.read_bytes()), end, count))
        if page % 50 == 0:
            print(f'{page+1} pages, {len(lines)} candles', flush=True)
    if len(lines) != 730*288:
        raise ValueError('extension size')
    content = (HEADER + ''.join(reversed(lines))).encode('ascii')
    with output.open('xb') as fd:
        with gzip.GzipFile(fileobj=fd, filename='', mode='wb', mtime=0) as f:
            f.write(content)
    print(f'{len(lines)} closed bars, decoded SHA-256 {hashlib.sha256(content).hexdigest()}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--offline', action='store_true')
    opt = parser.parse_args()
    collect(opt.cache, opt.output, opt.offline)
