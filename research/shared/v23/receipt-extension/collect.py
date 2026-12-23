"""Archive public 1m/5m responses and funding records with provenance."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile

import numpy as np
import pandas as pd

START = 1797379200000
END = START+6*86400000
MINUTE = 60000
SLOT = 8*60*MINUTE
BINANCE_DATA = 'https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/'
OK = 'https://okx.com'
BINANCE = 'https://www.binance.com'
COLS = ['t','open','high','low','close','volume']


def request(url):
    for n in range(3):
        try:
            req = Request(url,headers={'Accept':'*/*','User-Agent':'v23-research/1.0'})
            with urlopen(req,timeout=12) as res:
                b = res.read()
                return gzip.decompress(b) if res.headers.get('Content-Encoding')=='gzip' else b
        except (HTTPError, URLError, TimeoutError):
            if n==2:
                raise
            time.sleep(.4*(n+1))
    raise AssertionError('fetch failed')


def json_url(host,route,**params):
    return host+route+'?'+urlencode(params)


def unpack_bn(data, name):
    with ZipFile(BytesIO(data)) as z:
        assert z.namelist()==[name.removesuffix('.zip')+'.csv']
        q = pd.read_csv(z.open(z.namelist()[0]),float_precision='round_trip')
    v = q[['open_time','open','high','low','close','volume']].copy()
    v.columns = COLS
    return v


def unpack_ok(data):
    r=json.loads(data)
    assert r['code']=='0' and len(r['data']) and all(a[8]=='1' for a in r['data'])
    return pd.DataFrame([[int(row[0]),*(float(x) for x in row[1:5]),float(row[6])]
                         for row in r['data']],columns=COLS)


def collect_bn(folder,lag):
    metas, rows = [], []
    for offset in range(6):
        day = date(2026,12,16)+timedelta(days=offset)
        name = f'BTCUSDT-{lag}m-{day}.zip'
        url = f'{BINANCE_DATA}{lag}m/{name}'
        digest,text = request(url),request(url+'.CHECKSUM').decode()
        h = sha256(digest).hexdigest()
        assert text.split()==[h,name]
        (folder/name).write_bytes(digest)
        (folder/(name+'.CHECKSUM')).write_text(text)
        t = unpack_bn(digest,name)
        assert len(t)==1440//lag
        expected = np.arange(START+offset*86400000,START+(offset+1)*86400000,lag*MINUTE)
        np.testing.assert_array_equal(t.t,expected)
        metas.append(dict(venue='bn',kind=f'{lag}m',url=url,file=name,sha256=h,official=h,rows=len(t)))
        rows.append(t)
    return metas,pd.concat(rows,ignore_index=True)


def collect_ok(folder,lag):
    metas, rows = [], []
    after = END
    while after>START:
        url = json_url(OK,'/api/v5/market/history-candles',instId='BTC-USDT-SWAP',
                       bar=f'{lag}m',after=after,limit=300)
        payload=request(url)
        f=unpack_ok(payload)
        assert f.t.is_monotonic_decreasing and f.t.is_unique and f.t.max()<after
        path = f'okx-{lag}m-{after}.json.gz'
        (folder/path).write_bytes(gzip.compress(payload,mtime=0))
        metas.append(dict(venue='okx',kind=f'{lag}m',url=url,file=path,sha256=sha256(payload).hexdigest(),
                          official='',rows=len(f)))
        rows.append(f)
        after=int(f.t.min())
    v=pd.concat(rows,ignore_index=True)
    return metas,v[v.t>=START].sort_values('t').reset_index(drop=True)


def funding(folder,venue):
    if venue=='bn':
        url=json_url(BINANCE,'/fapi/v1/fundingRate',symbol='BTCUSDT',startTime=START-1000,endTime=END+1000,limit=25)
    else:
        url=json_url(OK,'/api/v5/public/funding-rate-history',instId='BTC-USDT-SWAP',limit=100)
    payload=request(url)
    raw=json.loads(payload)
    path=f'{venue}-funding.json.gz'
    (folder/path).write_bytes(gzip.compress(payload,mtime=0))
    if venue=='okx':
        assert raw['code']=='0'
        raw=raw['data']
    rows=[]
    for r in raw:
        key = 'symbol' if venue=='bn' else 'instId'
        assert r[key]==('BTCUSDT' if venue=='bn' else 'BTC-USDT-SWAP')
        t=int(r['fundingTime'])
        u=(t+SLOT//2)//SLOT*SLOT
        if START<=u<=END:
            assert abs(t-u)<=1000
            rate=float(r['fundingRate'] if venue=='bn' else r['realizedRate'])
            rows.append(dict(venue=venue,stamp=u,time_ms=t,rate=rate,
                             mark=float(r['markPrice']) if venue=='bn' else np.nan))
    a=pd.DataFrame(rows).sort_values('stamp')
    np.testing.assert_array_equal(a.stamp,np.arange(START,END+1,SLOT))
    assert np.isfinite(a.rate).all()
    return dict(venue=venue,kind='funding',url=url,file=path,sha256=sha256(payload).hexdigest(),
                official='',rows=len(rows)),a


def materialize(out):
    raw=out/'raw'
    raw.mkdir(parents=True,exist_ok=False)
    with ThreadPoolExecutor(max_workers=6) as pool:
        prices={(v,d):pool.submit(g,raw,d) for v,g in [('bn',collect_bn),('okx',collect_ok)] for d in (1,5)}
        rates={v:pool.submit(funding,raw,v) for v in ('okx','bn')}
        trace, costs = [], []
        for (v,d),future in prices.items():
            meta,f=future.result()
            trace.extend(meta)
            np.testing.assert_array_equal(f.t,np.arange(START,END,d*MINUTE))
            assert np.isfinite(f.values).all() and f.volume.ge(0).all()
            assert (f.low>0).all() and (f.high>=f[['open','close']].max(axis=1)).all()
            assert (f.low<=f[['open','close']].min(axis=1)).all()
            f.to_csv(out/f'{v}-{d}m.csv.gz',index=False,compression=dict(method='gzip',mtime=0))
            print(v,d,len(f),'archived',flush=True)
        for v,p in rates.items():
            event,cost=p.result()
            trace.append(event)
            costs.append(cost)
    pd.DataFrame(trace).to_csv(out/'sources.csv',index=False)
    pd.concat(costs,ignore_index=True).to_csv(out/'funding.csv',index=False)


if __name__=='__main__':
    import sys
    materialize(Path(sys.argv[1]))
