"""D8 fixed Binance USD-M BTCUSDT snapshot. Public klines only.

  python3 -B fetch_bn.py --fetch NEW_DIRECTORY
  python3 -B fetch_bn.py DIRECTORY

Without --fetch the command is fully offline. Times in bn.csv.gz are UTC
CLOSE milliseconds. Columns 2..10 follow research/binance.bin. The source
archive maps each requested URL to the exact UTF-8 response body.
"""
import argparse
from decimal import Decimal
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import time

START, END, STEP = 1797379200000, 1798720200000, 300_000
PAGE = 1200
N = (END-START)//STEP
BASE = 'https://fapi.binance.com/fapi/v1/'
FEEDS = [('klines', 'symbol'), ('indexPriceKlines', 'pair'), ('markPriceKlines', 'symbol')]


def pages():
    for key, param in FEEDS:
        for offset in range(0, N, PAGE):
            size = min(PAGE, N-offset)
            first = START+offset*STEP
            last = first+size*STEP-1
            url = (f'{BASE}{key}?{param}=BTCUSDT&interval=5m&startTime={first}'
                   f'&endTime={last}&limit={size}')
            yield key, first, size, url


def compressed(raw):
    stream = io.BytesIO()
    with gzip.GzipFile(filename='', mode='wb', fileobj=stream, mtime=0) as z:
        z.write(raw)
    return stream.getvalue()


def validate(key, first, size, body):
    rows = json.loads(body)
    if not isinstance(rows, list) or len(rows) != size:
        raise ValueError(f'wrong row count for {key} at {first}')
    for j, row in enumerate(rows):
        t = first + j*STEP
        if not isinstance(row, list) or len(row) != 12 or row[0] != t or row[6] != t+STEP-1:
            raise ValueError(f'bad time or row for {key} at {t}')
        o, h, l, c = map(Decimal, row[1:5])
        if not (0 < l <= min(o,c) <= max(o,c) <= h and h.is_finite()):
            raise ValueError(f'bad OHLC for {key} at {t}')
        if key == 'klines':
            v, quote, buy, buy_quote = (Decimal(row[i]) for i in (5, 7, 9, 10))
            if not (v.is_finite() and quote.is_finite() and v > 0 and quote > 0
                    and 0 <= buy <= v and 0 <= buy_quote <= quote and row[8] > 0):
                raise ValueError(f'bad trade volume at {t}')
    return rows


def download():
    payload = {}
    for key, first, size, url in pages():
        body = subprocess.check_output(['curl', '-fsS', '--max-time', '25', url]).decode('utf-8')
        validate(key, first, size, body)
        payload[url] = body
        print(key, first, size, flush=True)
        time.sleep(.55)
    return (json.dumps(payload, sort_keys=True, separators=(',', ':'))+'\n').encode()


def table(raw):
    payload = json.loads(raw)
    if set(payload) != {url for *_, url in pages()}:
        raise ValueError('wrong set of source requests')
    series = {key: [] for key, _ in FEEDS}
    for key, first, size, url in pages():
        series[key].extend(validate(key, first, size, payload[url]))
    lines = ['t,open,high,low,close,volume,quote,buy,index,mark']
    for k, i, m in zip(*series.values(), strict=True):
        if not k[0] == i[0] == m[0]:
            raise ValueError('misaligned feeds')
        lines.append(','.join(map(str, [k[0]+STEP, *k[1:6], k[7], k[9], i[4], m[4]])))
    if len(lines) != 4471 or int(lines[-1].split(',')[0]) != END:
        raise ValueError('incomplete source window')
    return ('\n'.join(lines)+'\n').encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--fetch', action='store_true')
    args = parser.parse_args()
    source, output = (args.directory / f for f in ['bn-source.json.gz', 'bn.csv.gz'])
    if args.fetch:
        args.directory.mkdir(exist_ok=False)
        raw = download()
        csv = table(raw)
        source.write_bytes(compressed(raw))
        output.write_bytes(compressed(csv))
    if table(gzip.decompress(source.read_bytes())) != gzip.decompress(output.read_bytes()):
        raise ValueError('output mismatch')
    for path in [source, output]:
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.name)
    print('verified 4470 aligned five-minute closes and taker volumes')


if __name__ == '__main__':
    main()
