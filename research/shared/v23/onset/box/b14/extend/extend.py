"""B14 addendum. Regenerate using --fetch OUT; offline verification uses inputs as OUT."""
import argparse
import csv
import gzip
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from pathlib import Path
import sys
import time

START, END = 1798820400000, 1798848000000
MIN, FIVE, SLOT = 60_000, 300_000, 28_800_000
HEAD = 't,open,high,low,close,volume'
OVERLAP = 15
BOX = Path(__file__).resolve().parents[2]


def queries(venue):
    for m in (1, 5, 15):
        step = m*MIN
        width = (300 if venue == 'okx' else 700)*step
        first = START - OVERLAP*MIN if m==1 else (START+step-1)//step*step
        for t in range(first, END, width):
            z = min(END, t+width)
            n = (z-t)//step
            if venue=='bn':
                url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT'
                       f'&interval={m}m&startTime={t}&endTime={z-1}&limit={n}')
            else:
                url = ('https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP'
                       f'&bar={m}m&after={z}&limit={n}')
            yield venue,f'{m}m',t,z,url
    if venue=='okx':
        yield venue,'buy',START,END,(
            'https://www.okx.com/api/v5/rubik/stat/taker-volume-contract?instId=BTC-USDT-SWAP'
            f'&period=5m&begin={START-1}&end={END-1}&limit=100')
        yield venue,'mark',START,END,(
            'https://www.okx.com/api/v5/market/history-mark-price-candles?instId=BTC-USDT-SWAP'
            f'&bar=5m&after={END}&limit={(END-START)//FIVE}')
        url = ('https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP'
               f'&limit=1&after={END+1}')
    else:
        url = ('https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT'
               f'&startTime={START+1}&endTime={END+999}&limit=100')
    yield venue,'rates',START,END,url


def collect(out, loader, reqs):
    assert time.time()*1000>=END+1000
    if out.exists():
        raise FileExistsError(out)
    cache = out.with_name(out.name+'-cache')
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        bodies = list(pool.map(loader, [(cache,i,q) for i,q in enumerate(reqs)]))
    return {q[-1]:body for q,body in zip(reqs,bodies,strict=True)}


def funding(venue,raw,marks):
    rows = json.loads(raw)
    if venue=='okx':
        assert rows['code']=='0'
        rows = rows['data']
    row, = rows
    assert 0 <= int(row['fundingTime'])-END < 1000
    if venue=='okx':
        assert row['instId']=='BTC-USDT-SWAP' and row['instType']=='SWAP'
        rate,mark = D(row['realizedRate']),marks[END]
    else:
        assert row['symbol']=='BTCUSDT'
        rate,mark = D(row['fundingRate']),D(row['markPrice'])
    assert rate.is_finite() and mark.is_finite() and mark>0
    return [(END,rate,mark)]


def rubik(raw):
    """OKX row = open time, sold contracts, bought contracts. One contract = 0.01 BTC."""
    data = json.loads(raw)
    assert data['code']=='0'
    for t,(ts,sell,buy) in zip(range(START, END, FIVE),data['data'][::-1],strict=True):
        assert t==int(ts)
        s,b = D(sell)/100,D(buy)/100
        ss,bb = s.quantize(D('.00000001')),b.quantize(D('.00000001'))
        assert min(s,b)>=0 and max(abs(s-ss),abs(b-bb))<D('.000000001')
        yield t+FIVE,ss,bb


def check(venue,rows,prior):
    with gzip.open(prior/f'{venue}-1m.csv.gz','rt') as f:
        history = list(csv.DictReader(f))
    with (prior/f'{venue}-funding.csv').open() as f:
        assert int(list(csv.DictReader(f))[-1]['t'])+SLOT==END
    prev = [tuple(D(r[k]) for k in HEAD.split(',')) for r in history[-OVERLAP:]]
    assert prev==[r[:6] for r in rows['1m'][:OVERLAP]]
    new = rows['1m'][OVERLAP:]
    assert len(new)==460 and new[0][0]==START+MIN and new[-1][0]==END
    for m in (5,15):
        i0 = (-START//MIN)%m
        for i,bar in zip(range(i0,len(new),m),rows[f'{m}m'],strict=True):
            s = new[i:i+m]
            assert (s[-1][0], s[0][1], max(x[2] for x in s), min(x[3] for x in s),
                    s[-1][4], sum(x[5] for x in s),
                    sum(x[6] for x in s) if venue=='bn' else None, sum(x[7] for x in s)) == bar
    five = []
    for i,bar in enumerate(rows['5m']):
        buy = bar[6]
        if venue=='okx':
            t,sell,buy = rows['buy'][i]
            assert t==bar[0] and sell+buy==bar[5], (t,sell,buy,bar[5])
        five.append((*bar[:6],buy))
    return new,five


def run(out,box,online):
    sys.path.insert(0,str(box))
    import box_archive as archive
    assert archive.END==START and END%SLOT==0
    jobs = [q for v in ('bn','okx') for q in queries(v)]
    src = out/'raw.json.gz'
    data = collect(out,archive.fetch,jobs) if online else json.loads(gzip.decompress(src.read_bytes()))
    assert set(data)=={q[-1] for q in jobs}
    tables,sources = {},[]
    for v in ('bn','okx'):
        rows = {k:[] for k in ('1m','5m','15m','buy','mark','rates')}
        for _,k,t,z,url in queries(v):
            raw=data[url]
            if k=='buy':
                batch=list(rubik(raw))
            elif k=='mark':
                batch=list(archive.marks(t,z,raw))
            elif k=='rates':
                batch=funding(v,raw,dict(rows['mark']))
            else:
                batch=list(archive.page(v,int(k[:-1]),t,z,raw))
            rows[k].extend(batch)
            sources.append((v,k,t,z,len(batch),hashlib.sha256(raw.encode()).hexdigest(),url))
        new,five = check(v,rows,box/'inputs')
        tables[f'{v}-1m.csv.gz']=archive.encode(HEAD,[r[:6] for r in new])
        tables[f'{v}-5m.csv.gz']=archive.encode(HEAD+',buy',five)
        tables[f'{v}-funding.csv']=archive.encode('t,rate,mark',rows['rates'])
        print(v,len(new),'minutes,',len(five),'5m with buy,',len(rows['15m']),'15m,',len(rows['rates']),'funding')
    tables['sources.csv']=archive.encode('venue,kind,from_ms,to_ms,rows,sha256,url',sources)
    if online:
        out.mkdir(parents=True,exist_ok=False)
        body=(json.dumps(data,sort_keys=True,separators=(',',':'))+'\n').encode()
        src.write_bytes(gzip.compress(body,mtime=0))
    for name,body in tables.items():
        path=out/name
        if online:
            path.write_bytes(gzip.compress(body,mtime=0) if name.endswith('.gz') else body)
        test=path.read_bytes()
        assert (gzip.decompress(test) if name.endswith('.gz') else test)==body,name


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--fetch',action='store_true')
    p.add_argument('--box',type=Path,default=BOX)
    a=p.parse_args()
    run(a.out,a.box.resolve(),a.fetch)
