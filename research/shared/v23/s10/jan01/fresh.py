"""Read-only BTC input archive. t = close boundary in milliseconds, volume and
buy = BTC. OKX does not provide active buy on this endpoint, left blank.
Verify offline with python3 -B fresh.py inputs, refetch into a new directory
with python3 -B fresh.py --fetch NEW_DIR. Adapted from V23 t9/fetch.py.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import time

START = int(datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc).timestamp()*1000)
END = int(datetime(2027, 1, 1, 14, 0, tzinfo=timezone.utc).timestamp()*1000)
MINUTE = 60_000


def pages(venue):
    for m in (5, 1):
        step = MINUTE*m
        cap = 300 if venue=='okx' else 900
        for stop in range(END, START, -cap*step):
            begin = max(stop-cap*step, START)
            count = (stop-begin)//step
            if venue=='okx':
                url = ('https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP'
                       f'&bar={m}m&after={stop}&limit={count}')
            else:
                base = ('https://fapi.binance.com/fapi/v1' if venue == 'bn'
                        else 'https://data-api.binance.vision/api/v3')
                url = (f'{base}/klines?symbol=BTCUSDT'
                       f'&interval={m}m&startTime={begin}&endTime={stop-1}&limit={count}')
            yield m, begin, stop, url


def page(venue, m, begin, stop, body):
    data = json.loads(body)
    if venue=='okx':
        if data.get('code')!='0':
            raise ValueError(f'OKX API code {data.get("code")}')
        rows = data['data'][::-1]
    else:
        rows = data
    if not isinstance(rows,list):
        raise ValueError('unexpected response')
    step = m*MINUTE
    for t, row in zip(range(begin,stop,step),rows,strict=True):
        if not isinstance(row,list) or int(row[0])!=t:
            raise ValueError(f'wrong timestamp {venue} {m}m {t}')
        if venue=='okx':
            if len(row)!=9 or row[8]!='1' or Decimal(row[5])/100!=Decimal(row[6]):
                raise ValueError(f'OKX candle unconfirmed or volume inconsistent {t}')
            volume = Decimal(row[6])
            buy = None
        else:
            if len(row)!=12 or row[6]!=t+step-1 or row[8]<=0:
                raise ValueError(f'Binance candle close or trades invalid {t}')
            volume = Decimal(row[5])
            buy = Decimal(row[9])
        op, high, low, close = map(Decimal,row[1:5])
        quote = Decimal(row[7])
        if not (0<low<=min(op,close)<=max(op,close)<=high and high.is_finite()
                and 0<volume and volume.is_finite() and low*volume<=quote<=high*volume):
            raise ValueError(f'invalid OHLCV {venue} {m}m {t}')
        if buy is not None and not (0<=buy<=volume and low*buy<=Decimal(row[10])<=high*buy):
            raise ValueError(f'bad taker volume {venue} {m}m {t}')
        yield t+step, op, high, low, close, volume, buy, quote


def verify(venue, raw):
    payload = json.loads(raw)
    if set(payload)!={url for *_,url in pages(venue)}:
        raise ValueError('unexpected or missing source URL')
    by_m = {1:[], 5:[]}
    for m, start, stop, url in pages(venue):
        by_m[m] = list(page(venue,m,start,stop,payload[url])) + by_m[m]
    one, five = by_m[1], by_m[5]
    if (len(one),len(five))!=(1800,360):
        raise ValueError('incomplete archive')
    for k, five_bar in enumerate(five):
        group = one[k*5:k*5+5]
        agg = (group[-1][0],group[0][1],max(r[2] for r in group),min(r[3] for r in group),
               group[-1][4],sum(r[5] for r in group),
               None if venue=='okx' else sum(r[6] for r in group),sum(r[7] for r in group))
        if agg!=five_bar:
            raise ValueError(f'minutes do not match {venue} {five_bar[0]}')
    return {f'{venue}-{m}m.csv.gz': ('t,open,high,low,close,volume,buy\n'+
            ''.join(','.join('' if x is None else str(x) for x in row[:7])+'\n' for row in rows)).encode()
            for m, rows in by_m.items()}


def fetch(venue):
    payload = {}
    for m, start, stop, url in pages(venue):
        body = subprocess.check_output(['curl','-q','-fsS','--max-time','25',url]).decode()
        count = len(list(page(venue,m,start,stop,body)))
        payload[url] = body
        print(venue,m,start,stop,count,flush=True)
        time.sleep(.55)
    return (json.dumps(payload,sort_keys=True,separators=(',',':'))+'\n').encode()


def run(out, download):
    if download:
        if time.time()*1000<END:
            raise ValueError('snapshot not closed yet')
        out.mkdir(exist_ok=False,parents=True)
    manifest = ['source,interval_ms,open_ms,end_ms,rows,sha256,url']
    for venue in ('bn','spot','okx'):
        path = out / f'{venue}-raw.json.gz'
        if download:
            path.write_bytes(gzip.compress(fetch(venue),mtime=0))
        payload = gzip.decompress(path.read_bytes())
        tables = verify(venue,payload)
        raw = json.loads(payload)
        for m,begin,stop,url in pages(venue):
            digest = hashlib.sha256(raw[url].encode()).hexdigest()
            manifest.append(f'{venue},{m*MINUTE},{begin},{stop},{(stop-begin)//(MINUTE*m)},{digest},{url}')
        for name, table in tables.items():
            if download:
                (out/name).write_bytes(gzip.compress(table,mtime=0))
            if gzip.decompress((out/name).read_bytes())!=table:
                raise ValueError(f'verification failed: {name}')
        for p in [path,*(out/k for k in tables)]:
            print(hashlib.sha256(p.read_bytes()).hexdigest(),p.name)


    path = out/'sources.csv'
    data = ('\n'.join(manifest)+'\n').encode()
    if download:
        path.write_bytes(data)
    if path.read_bytes()!=data:
        raise ValueError('source manifest mismatch')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fetch',action='store_true')
    p.add_argument('out',type=Path)
    a=p.parse_args()
    run(a.out,a.fetch)
