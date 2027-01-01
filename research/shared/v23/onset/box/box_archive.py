"""Extend onset/inputs without modifying its frozen BTC perpetual history.

Offline verification: python3 -B box_archive.py inputs
New download: python3 -B box_archive.py --fetch OTHER_DIR
t is UTC close / nominal settlement in milliseconds. Volume is BTC.
OKX mark is the close of the 5m mark-price bar ending at settlement.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from minute_archive import END as START, MINUTE, SLOT, fetch, page

END = 1798820400000  # 2027-01-01 16:20 UTC
OVERLAP = 15
DUE = range((START // SLOT + 1)*SLOT, END+1, SLOT)


def requests():
    for venue in ('bn', 'okx'):
        for kind, m, first, cap in [
            ('1m', 1, START-OVERLAP*MINUTE, 900 if venue=='bn' else 300),
            ('5m', 5, START, 500 if venue=='bn' else 300),
            ('15m', 15, START, 200),
            ('mark', 5, START, 100)
        ]:
            if kind=='mark' and venue=='bn':
                continue
            step = m*MINUTE
            last = END//step*step
            for a in range(first,last,step*cap):
                b = min(last, a+step*cap)
                n = (b-a)//step
                if venue=='bn':
                    url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT'
                           f'&interval={m}m&startTime={a}&endTime={b-1}&limit={n}')
                else:
                    endpoint = 'history-mark-price-candles' if kind=='mark' else 'history-candles'
                    url = (f'https://www.okx.com/api/v5/market/{endpoint}?instId=BTC-USDT-SWAP'
                           f'&bar={m}m&after={b}&limit={n}')
                yield venue, kind, a, b, url
        if venue=='bn':
            url = ('https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT'
                   f'&startTime={START+1}&endTime={END}&limit=100')
        else:
            url = ('https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP'
                   f'&limit={len(DUE)}&after={END}')
        yield venue, 'rates', START, END, url


def download(cache):
    if time.time()*1000<END:
        raise ValueError('candles not yet closed')
    cache.mkdir(exist_ok=True, parents=True)
    items = list(requests())
    with ThreadPoolExecutor(3) as pool:
        raw = list(pool.map(fetch, [(cache,n,req) for n,req in enumerate(items)]))
    return {req[-1]:body for req,body in zip(items,raw,strict=True)}


def marks(a,b,raw):
    r = json.loads(raw)
    if r.get('code')!='0':
        raise ValueError('bad mark response')
    for t,row in zip(range(a,b,5*MINUTE),r['data'][::-1],strict=True):
        if len(row)!=6 or int(row[0])!=t or row[-1]!='1':
            raise ValueError(f'bad mark candle {t}')
        op,hi,lo,cl = map(Decimal,row[1:5])
        if not (0<lo<=min(op,cl)<=max(op,cl)<=hi and hi.is_finite()):
            raise ValueError(f'bad mark price {t}')
        yield t+5*MINUTE,cl


def rates(venue,raw,prices):
    r = json.loads(raw)
    if venue=='okx':
        if r.get('code')!='0':
            raise ValueError('bad funding response')
        r = r['data'][::-1]
    for t,row in zip(DUE,r,strict=True):
        if not 0<=int(row['fundingTime'])-t<1000:
            raise ValueError(f'funding timestamp mismatch {t}')
        if venue=='bn':
            if row.get('symbol')!='BTCUSDT':
                raise ValueError('Binance contract mismatch')
            rate,price = Decimal(row['fundingRate']),Decimal(row['markPrice'])
        else:
            if row.get('instId')!='BTC-USDT-SWAP' or row.get('instType')!='SWAP':
                raise ValueError('OKX contract mismatch')
            rate,price = Decimal(row['realizedRate']),prices[t]
        if not (rate.is_finite() and price.is_finite() and price>0):
            raise ValueError(f'bad settlement {t}')
        yield t,rate,price


def extend(venue,prior,rows):
    with gzip.open(prior/f'{venue}-1m.csv.gz','rt') as f:
        history = list(csv.DictReader(f))
    overlap = [tuple(Decimal(row[k]) for k in ('t','open','high','low','close','volume'))
               for row in history[-OVERLAP:]]
    if overlap!=[r[:6] for r in rows['1m'][:OVERLAP]]:
        raise ValueError(f'{venue} mismatch in overlap')
    with (prior/f'{venue}-funding.csv').open() as f:
        last = list(csv.DictReader(f))[-1]
    if int(last['t'])+SLOT!=rows['rates'][0][0]:
        raise ValueError(f'{venue} discontinuous funding')
    new = rows['1m'][OVERLAP:]
    if new[0][0]!=START+MINUTE or new[-1][0]!=END or len(new)!=(END-START)//MINUTE:
        raise ValueError(f'{venue} discontinuous minutes')
    for m in (5,15):
        for i,bar in zip(range(0,len(new)-m+1,m),rows[f'{m}m'],strict=True):
            g = new[i:i+m]
            aggregate = (g[-1][0], g[0][1], max(r[2] for r in g), min(r[3] for r in g),
                         g[-1][4], sum(r[5] for r in g),
                         sum(r[6] for r in g) if venue=='bn' else None,
                         sum(r[7] for r in g))
            if bar!=aggregate:
                raise ValueError(f'{venue} {m}m aggregate mismatch {bar} vs {aggregate}')
    return new


def encode(header,rows):
    return (header+'\n'+''.join(','.join(map(str,row))+'\n' for row in rows)).encode()


def verify(data,prior):
    if set(data)!={r[-1] for r in requests()}:
        raise ValueError('unexpected source list')
    source = []
    out = {}
    for venue in ('bn','okx'):
        rows = {k:[] for k in ('1m','5m','15m','mark','rates')}
        for v,k,a,b,url in requests():
            if v!=venue:
                continue
            raw = data[url]
            if k=='mark':
                batch = list(marks(a,b,raw))
            elif k=='rates':
                batch = list(rates(venue,raw,dict(rows['mark'])))
            else:
                batch = list(page(v,int(k[:-1]),a,b,raw))
            rows[k].extend(batch)
            source.append((v,k,a,b,len(batch),hashlib.sha256(raw.encode()).hexdigest(),url))
        new = extend(venue,prior,rows)
        out[f'{venue}-1m.csv.gz'] = encode('t,open,high,low,close,volume',(r[:6] for r in new))
        out[f'{venue}-funding.csv'] = encode('t,rate,mark',rows['rates'])
        if venue=='okx':
            out['okx-mark-5m.csv'] = encode('t,mark',rows['mark'])
        print(venue, len(new), 'new minutes,',len(rows['5m']),'5m,',len(rows['15m']),
              '15m,',len(rows['rates']),'settlements,',OVERLAP,'overlap minutes matched')
    out['sources.csv'] = encode('venue,kind,from_ms,to_ms,rows,sha256,url',source)
    return out


def run(out,prior,fetch_data,cache):
    src = out/'raw.json.gz'
    if fetch_data:
        if out.exists():
            raise FileExistsError(out)
        data = download(cache)
        raw = (json.dumps(data,sort_keys=True,separators=(',',':'))+'\n').encode()
    else:
        raw = gzip.decompress(src.read_bytes())
    tables = verify(json.loads(raw),prior)
    if fetch_data:
        out.mkdir(parents=True,exist_ok=False)
        src.write_bytes(gzip.compress(raw,mtime=0))
    for name,body in tables.items():
        path = out/name
        if fetch_data:
            path.write_bytes(gzip.compress(body,mtime=0) if name.endswith('.gz') else body)
        found = path.read_bytes()
        if (gzip.decompress(found) if name.endswith('.gz') else found)!=body:
            raise ValueError('archive differs: '+name)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--fetch',action='store_true')
    p.add_argument('--prior',type=Path,default=HERE.parent/'inputs')
    p.add_argument('--cache',type=Path)
    a = p.parse_args()
    run(a.out,a.prior,a.fetch,a.cache or a.out.with_name(a.out.name+'-cache'))
