"""Public five-minute OKX replay inputs. Run fetch, then verify offline.

The taker-volume endpoint has much shorter retention than candles. Never
impute missing rows. OKX labels bars by opening time. Output t is close time.
"""
import csv
import gzip
import hashlib
import io
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
BEGIN, END, STEP = 1797379200000, 1798720200000, 300000
BASE = 'https://www.okx.com/api/v5/'
SYMBOL = 'BTC-USDT-SWAP'
SOURCES = {
    'trade': ('market/history-candles', SYMBOL),
    'index': ('market/history-index-candles', 'BTC-USDT'),
    'mark': ('market/history-mark-price-candles', SYMBOL),
    'flow': ('rubik/stat/taker-volume-contract', SYMBOL),
}
RAW = HERE / 'okx-raw'
COLS = ('t', 'open', 'high', 'low', 'close', 'volume', 'quote', 'buy', 'index', 'mark')


def require(test, message):
    if not test:
        raise ValueError(message)


def pages(name):
    path, inst = SOURCES[name]
    cap = 96 if name == 'flow' else 300
    for end in range(END, BEGIN, -cap * STEP):
        start = max(end - cap * STEP, BEGIN)
        url = BASE + path + '?instId=' + inst
        if name == 'flow':
            url += f'&period=5m&begin={start-1}&end={end-1}&limit=100'
        else:
            url += f'&bar=5m&after={end}&limit={(end-start)//STEP}'
        yield RAW / f'{name}-{end}.json.gz', url, start, end


def decode(raw, url):
    response = json.loads(raw)
    require(response.get('code') == '0' and isinstance(response.get('data'), list),
            f'OKX error {url} {response.get("code")} {response.get("msg")}')
    return response['data']


def fetch(name):
    for path, url, start, end in pages(name):
        if path.exists():
            rows = decode(gzip.decompress(path.read_bytes()), url)
        else:
            time.sleep(0.8)
            raw = subprocess.check_output(['curl', '-q', '-fsS', '--max-time', '20', url])
            rows = decode(raw, url)
            with path.open('xb') as f:
                f.write(gzip.compress(raw, mtime=0))
        print(name, end, len(rows), flush=True)
        if name == 'flow' and not rows:
            break


def cached(start):
    """URLs identical to event-rank/pressure.py for preserved 8-hour pages."""
    return (BASE + 'rubik/stat/taker-volume-contract?instId=' + SYMBOL
            + f'&period=5m&begin={start-STEP}&end={start+96*STEP-1}&limit=100')


def archive(folder):
    with (folder / 'sources.csv').open() as source:
        for row in csv.DictReader(source):
            if row['file'].startswith('raw/okx-') and int(row['rows']):
                start = int(Path(row['file']).stem.split('.')[0].split('-')[1])
                require(row['url'] == cached(start), 'unexpected archived endpoint')
                page = (folder / row['file']).read_bytes()
                require(hashlib.sha256(gzip.decompress(page)).hexdigest() == row['raw_sha256'],
                        'changed event-rank source')
                dest = RAW / f'cached-{start}.json.gz'
                if dest.exists():
                    require(dest.read_bytes() == page, 'changed local copy')
                else:
                    dest.write_bytes(page)


def load(name, manifest):
    rows = {}
    if name == 'cached':
        source = ((RAW / f'cached-{t}.json.gz', cached(t), t, t+96*STEP)
                  for t in range(1798099200000, 1798502400000, 96*STEP))
    else:
        source = pages(name)
    for path, url, start, end in source:
        raw = gzip.decompress(path.read_bytes())
        data = decode(raw, url)
        manifest.append((path.relative_to(HERE).as_posix(), url, len(data), hashlib.sha256(raw).hexdigest()))
        if not data and name == 'flow':
            break
        times = [int(row[0]) for row in data]
        if name in ('cached', 'flow'):
            require(times == list(range(end-STEP, end-(len(data)+1)*STEP, -STEP))
                    and times and times[-1] >= start, 'taker timestamps')
        else:
            require(times == list(range(end-STEP, start-1, -STEP)), 'candle timestamps')
        for t, row in zip(times, data, strict=True):
            require(t not in rows, 'duplicate source timestamp')
            if name in ('cached', 'flow'):
                require(len(row) == 3, 'taker fields')
            else:
                require(len(row) == (9 if name == 'trade' else 6) and row[-1] == '1', 'unconfirmed')
                o, h, l, c = map(Decimal, row[1:5])
                require(0 < l <= min(o, c) <= max(o, c) <= h, 'price range')
            rows[t] = row
    return rows


def encode(header, data):
    out = io.StringIO()
    w = csv.writer(out, lineterminator='\n')
    w.writerow(header)
    w.writerows(data)
    return out.getvalue().encode()


def combine():
    sources = []
    trades, index, mark, fresh, saved = [load(name, sources) for name in (*SOURCES, 'cached')]
    common = saved.keys() & fresh.keys()
    require(all(fresh[t] == saved[t] for t in common), 'Rubik overlap changed')
    flow = saved | fresh
    rows, mismatch = [], []
    for t in range(BEGIN, END, STEP):
        candle = trades[t]
        contracts, btc, quote = map(Decimal, candle[5:8])
        require(contracts / 100 == btc and btc > 0 and quote > 0, 'contract scale')
        require(Decimal(candle[3]) * btc <= quote <= Decimal(candle[2]) * btc, 'turnover')
        buy = ''
        if t in flow:
            raw = list(map(Decimal, flow[t][1:]))
            lots = [round(x, 2) for x in raw]
            require(all(x.is_finite() and 0 <= x < 10**12 for x in raw), 'invalid contract count')
            if (all(abs(x-y) < Decimal('.000001') for x, y in zip(raw, lots, strict=True))
                    and abs(sum(lots)/100 - btc) <= Decimal('.0000001')):
                buy = lots[1] / 100
            else:
                mismatch.append(t)
        rows.append((t+STEP, *candle[1:5], candle[6], candle[7], buy, index[t][4], mark[t][4]))
    print('rows', len(rows), 'fresh', len(fresh), 'cached', len(saved), 'identical', len(common),
          'first_flow_open', min(flow), 'buy_valid', len(flow)-len(mismatch), 'bad_opens', mismatch)
    manifest = encode(['file', 'url', 'rows', 'raw_sha256'], sources)
    return encode(COLS, rows), manifest


def main(args):
    if len(args) == 2 and args[0] == 'fetch':
        RAW.mkdir(exist_ok=True)
        archive(Path(args[1]))
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(fetch, SOURCES))
        rows, manifest = combine()
        with (HERE / 'okx.csv.gz').open('xb') as f:
            f.write(gzip.compress(rows, mtime=0))
        with (HERE / 'okx-sources.csv').open('xb') as f:
            f.write(manifest)
    elif args == ['verify']:
        rows, manifest = combine()
        require(manifest == (HERE / 'okx-sources.csv').read_bytes(), 'manifest mismatch')
        require(rows == gzip.decompress((HERE / 'okx.csv.gz').read_bytes()), 'output mismatch')
    else:
        raise SystemExit('okx.py verify | okx.py fetch /path/to/v23/event-rank/flow-inputs')


if __name__ == '__main__':
    main(sys.argv[1:])
