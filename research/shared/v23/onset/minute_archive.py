"""Rebuild the public BTC perpetual minute and funding archive.

All t are UTC nominal close/settlement times in ms. Decimal BTC volume.
Verify offline: python3 -B minute_archive.py inputs
Fetch independent copy: python3 -B minute_archive.py --fetch OTHER_DIR
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import time

START = 1797379200000
END = 1798720200000
MINUTE = 60000
SLOT = 480*MINUTE
DEFAULT_FIVE = Path(__file__).resolve().parents[1]/"d8"/"flow"/"inputs"


def requests():
    for venue in ['bn','okx']:
        rate_url = (
            f'https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&startTime={START+1000}&endTime={END}&limit=100'
            if venue=='bn' else
            f'https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=46&after={END}')
        yield venue, 'rates', START, END, rate_url
        cap = 300 if venue=='okx' else 900
        for begin in range(START,END,cap*MINUTE):
            stop=min(END,begin+cap*MINUTE)
            count=(stop-begin)//MINUTE
            if venue=='okx':
                url=('https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP'
                     f'&bar=1m&after={stop}&limit={count}')
            else:
                url=('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT'
                     f'&interval=1m&startTime={begin}&endTime={stop-1}&limit={count}')
            yield venue, 'bars', begin, stop, url


def fetch(arg):
    out,n,req=arg
    venue,kind,begin,stop,url=req
    target=out/f'{n:03d}.json'
    if not target.exists():
        time.sleep(.55)
        for attempt in range(3):
            proc=subprocess.run(['curl','-q','-sS','--max-time','25','--write-out','%{http_code}',url],capture_output=True)
            body,code=proc.stdout[:-3],proc.stdout[-3:]
            if code in (b'401',b'403',b'418',b'429'):
                raise RuntimeError(f'API unavailable: {code!r}')
            if proc.returncode==0 and code==b'200':
                if venue=='okx' and json.loads(body)['code']!='0':
                    raise RuntimeError('OKX response error')
                target.write_bytes(body)
                break
            time.sleep(2**attempt)
    print(n,venue,kind,flush=True)
    return target.read_text()


def download(path):
    cache=path/'cache'
    cache.mkdir(exist_ok=True,parents=True)
    items=list(requests())
    with ThreadPoolExecutor(3) as pool:
        raw=list(pool.map(fetch,[(cache,n,req) for n,req in enumerate(items)]))
    return {t[-1]:body for t,body in zip(items,raw,strict=True)}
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



def rates(venue,raw,marks):
    data=json.loads(raw)
    if venue=='okx':
        if data['code']!='0':
            raise ValueError('OKX funding not confirmed')
        data=data['data'][::-1]
    for t,row in zip(range(START+SLOT,END+1,SLOT),data,strict=True):
        paid=int(row['fundingTime'])
        if not 0<=paid-t<1000:
            raise ValueError(f'funding time {paid} does not match {t}')
        if venue=='okx':
            if row['instId']!='BTC-USDT-SWAP' or row['instType']!='SWAP':
                raise ValueError('OKX contract mismatch')
            fee=Decimal(row['realizedRate'])
            mark=marks[t]
        else:
            if row['symbol']!='BTCUSDT':
                raise ValueError('Binance contract mismatch')
            fee=Decimal(row['fundingRate'])
            mark=Decimal(row['markPrice'])
        if not (mark.is_finite() and mark>0 and fee.is_finite()):
            raise ValueError(f'invalid settlement {t}')
        yield t,fee,mark


def verify(data,five):
    reqs=list(requests())
    if set(data)!={r[-1] for r in reqs}:
        raise ValueError('source manifest disagreement')
    source=['venue,kind,from_ms,to_ms,rows,sha256,url']
    tables={}
    for venue in ('bn','okx'):
        one,settle=[],[]
        with gzip.open(five/f'{venue}.csv.gz','rt') as f:
            original=list(csv.DictReader(f))
        marks={int(r['t']):Decimal(r['mark']) for r in original}
        for name,kind,start,stop,url in reqs:
            if name!=venue:
                continue
            raw=data[url]
            if kind=='rates':
                batch=list(rates(venue,raw,marks))
                settle+=batch
            else:
                batch=list(page(venue,1,start,stop,raw))
                one+=batch
            digest=hashlib.sha256(raw.encode()).hexdigest()
            source.append(f'{name},{kind},{start},{stop},{len(batch)},{digest},{url}')
        if len(original)!=4470 or len(one)!=22350 or len(settle)!=46:
            raise ValueError('wrong archive lengths')
        for k,row in enumerate(original):
            g=one[5*k:5*k+5]
            agg=(g[-1][0],g[0][1],max(q[2] for q in g),min(q[3] for q in g),
                 g[-1][4],sum(q[5] for q in g),sum(q[7] for q in g))
            target=tuple(Decimal(row[k]) for k in ('t','open','high','low','close','volume','quote'))
            if agg!=target:
                raise ValueError(f'{venue} mismatch at {k}: {agg} vs {target}')
            if venue=='bn' and sum(q[6] for q in g)!=Decimal(row['buy']):
                raise ValueError(f'{venue} taker volume mismatch at {k}')
        tables[f'{venue}-1m.csv.gz']=('t,open,high,low,close,volume\n'+
             ''.join(','.join(map(str,r[:6]))+'\n' for r in one)).encode()
        tables[f'{venue}-funding.csv']=('t,rate,mark\n'+
             ''.join(','.join(map(str,r))+'\n' for r in settle)).encode()
        print(venue, len(one), 'minutes',len(original),'aggregates',len(settle),'settlements')
    tables['sources.csv']=('\n'.join(source)+'\n').encode()
    return tables


def run(path,five,fetch_data,cache):
    src=path/'raw.json.gz'
    if fetch_data:
        if time.time()*1000<END:
            raise ValueError('not all candles closed')
        path.mkdir(parents=True,exist_ok=False)
        data=download(cache)
        raw=(json.dumps(data,sort_keys=True,separators=(',',':'))+'\n').encode()
        src.write_bytes(gzip.compress(raw,mtime=0))
    tables=verify(json.loads(gzip.decompress(src.read_bytes())),five)
    for key,body in tables.items():
        p=path/key
        if fetch_data:
            p.write_bytes(gzip.compress(body,mtime=0) if key.endswith('.gz') else body)
        found=p.read_bytes()
        if (gzip.decompress(found) if key.endswith('.gz') else found)!=body:
            raise ValueError('archive changed: '+key)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--fetch',action='store_true')
    p.add_argument('--five',type=Path,default=DEFAULT_FIVE)
    p.add_argument('--cache',type=Path)
    a=p.parse_args()
    run(a.out,a.five,a.fetch,a.cache or a.out.with_name(a.out.name+'-cache'))
