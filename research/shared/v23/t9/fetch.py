"""Frozen two-venue BTC perpetual OHLCV input for the post-D8 replay.

Offline: python3 -B fetch.py snapshot
Refetch into a fresh directory: python3 -B fetch.py --fetch NEW_DIR
Each source gzip wraps a JSON map of endpoint URL to exact UTF-8 body.
CSV t is UTC close milliseconds. Volume is BTC.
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

START = int(datetime(2026, 12, 30, 12, 30, tzinfo=timezone.utc).timestamp()*1000)
END = int(datetime(2027, 1, 1, 1, 30, tzinfo=timezone.utc).timestamp()*1000)
MINUTE = 60_000


def pages(venue):
    for m in (5, 1):
        step = MINUTE*m
        cap = 300 if venue=='okx' else 1200
        for stop in range(END, START, -cap*step):
            begin = max(stop-cap*step, START)
            count = (stop-begin)//step
            if venue=='okx':
                url = ('https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP'
                       f'&bar={m}m&after={stop}&limit={count}')
            else:
                url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT'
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
        else:
            if len(row)!=12 or row[6]!=t+step-1 or row[8]<=0:
                raise ValueError(f'Binance candle close or trades invalid {t}')
            volume = Decimal(row[5])
        op, high, low, close = map(Decimal,row[1:5])
        quote = Decimal(row[7])
        if not (0<low<=min(op,close)<=max(op,close)<=high and high.is_finite()
                and 0<volume and volume.is_finite() and low*volume<=quote<=high*volume):
            raise ValueError(f'invalid OHLCV {venue} {m}m {t}')
        yield t+step, op, high, low, close, volume


def verify(venue, raw):
    payload = json.loads(raw)
    if set(payload)!={url for *_,url in pages(venue)}:
        raise ValueError('unexpected or missing source URL')
    by_m = {1:[], 5:[]}
    for m, start, stop, url in pages(venue):
        by_m[m] = list(page(venue,m,start,stop,payload[url])) + by_m[m]
    one, five = by_m[1], by_m[5]
    if (len(one),len(five))!=(2220,444):
        raise ValueError('incomplete archive')
    for k, five_bar in enumerate(five):
        group = one[k*5:k*5+5]
        agg = (group[-1][0],group[0][1],max(r[2] for r in group),min(r[3] for r in group),
               group[-1][4],sum(r[5] for r in group))
        if agg!=five_bar:
            raise ValueError(f'minutes do not match {venue} {five_bar[0]}')
    return {f'{venue}-{m}m.csv.gz': ('t,open,high,low,close,volume\n'+
            ''.join(','.join(map(str,row))+'\n' for row in rows)).encode()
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
    for venue in ('bn','okx'):
        path = out / f'{venue}-raw.json.gz'
        if download:
            path.write_bytes(gzip.compress(fetch(venue),mtime=0))
        tables = verify(venue,gzip.decompress(path.read_bytes()))
        for name, table in tables.items():
            if download:
                (out/name).write_bytes(gzip.compress(table,mtime=0))
            if gzip.decompress((out/name).read_bytes())!=table:
                raise ValueError(f'verification failed: {name}')
        for p in [path,*(out/k for k in tables)]:
            print(hashlib.sha256(p.read_bytes()).hexdigest(),p.name)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fetch',action='store_true')
    p.add_argument('out',type=Path)
    a=p.parse_args()
    run(a.out,a.fetch)
