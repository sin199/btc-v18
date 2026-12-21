"""Archive spot close and base volume from the two official public sources."""
import argparse
import csv
import hashlib
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import URLError
from zipfile import BadZipFile, ZipFile

import numpy as np
import pandas as pd
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'minute'))
from collect import fetch

STEP = 300000
DAY = 288 * STEP
START = 1702771200000
END = START + 1095 * DAY
OK = 'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT&bar=5m'
BN = 'https://data.binance.vision/data/spot/{}/klines/BTCUSDT/5m/'


def hashof(raw):
    return hashlib.sha256(raw).hexdigest()


def read_public(url, cache):
    path = cache / hashof(url.encode())
    if not path.exists():
        time.sleep(.42)
        raw = fetch(url)
        path.write_bytes(raw)
    return path.read_bytes()


def jobs():
    for period in pd.period_range('2023-12','2026-11',freq='M'):
        start = period.start_time.value//1000000
        yield 'bn',start,start+period.days_in_month*DAY,BN.format('monthly')+f'BTCUSDT-5m-{period}.zip'
    for start in range(END-15*DAY, END, DAY):
        name = str(pd.Timestamp(start,unit='ms').date())
        yield 'bn',start,start+DAY,BN.format('daily')+f'BTCUSDT-5m-{name}.zip'
    for start in range(START,END,DAY):
        yield 'okx',start,start+DAY,OK+f'&limit=288&after={start+DAY}'


def unpack_bn(raw, url, start):
    with ZipFile(io.BytesIO(raw)) as z:
        csvname=url.split('/')[-1].replace('.zip','.csv')
        rows=list(csv.reader(io.TextIOWrapper(z.open(csvname),encoding='utf-8')))
    scale = 1000 if start>=1735689600000 else 1
    result=[]
    for r in rows:
        t,rem=divmod(int(r[0]),scale)
        if rem or int(r[6])!=(t+STEP)*scale-1:
            raise ValueError('exchange time precision')
        result.append((t,*map(float,r[1:6])))
    return np.asarray(result)


def parse(venue, url, raw, start, end):
    if venue=='bn':
        a=unpack_bn(raw,url,start)
    else:
        response=json.loads(raw)
        if response['code']!='0' or any(r[8]!='1' for r in response['data']):
            raise ValueError('unconfirmed')
        a=np.asarray([r[:6] for r in response['data'][::-1] if start<=int(r[0])<end],float)
    if not len(a) or not np.array_equal(a[:,0],np.arange(start,end,STEP)):
        raise ValueError('missing exchange interval')
    t,o,h,l,c,v=a.T
    if not (np.isfinite(a).all() and (l>0).all() and (v>=0).all() and
            (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()):
        raise ValueError('candle')
    return a[:,[0,4,5]]


def request(job,cache):
    venue,start,end,primary=job
    urls=[primary]
    if venue=='okx':
        urls.extend([OK+f'&after={end}&limit=300', OK+f'&limit=300&after={end+6*STEP}'])
    attempts=[]
    for url in urls:
        row=dict(venue=venue,start=start,end=end,url=url,status='ok',sha256='',official='',rows=0)
        attempts.append(row)
        try:
            raw=read_public(url,cache)
            row['sha256']=hashof(raw)
            if venue=='bn':
                record=read_public(url+'.CHECKSUM',cache).decode().split()
                if record!=[row['sha256'],url.split('/')[-1]]:
                    raise ValueError('official digest mismatch')
                row['official']=record[0]
            a=parse(venue,url,raw,start,end)
            row['rows']=len(a)
            return attempts,a
        except (ValueError,KeyError,URLError,TimeoutError,BadZipFile,IndexError) as error:
            row['status']=str(error)[:85]
    return attempts,None


def run(out,cache):
    cache.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=False)
    batches={'bn':[],'okx':[]}
    attempts=[]
    with ThreadPoolExecutor(4) as pool:
        for i,(records,frame) in enumerate(pool.map(lambda job:request(job,cache),jobs())):
            attempts.extend(records)
            if frame is not None:
                batches[records[-1]['venue']].append(frame)
            if i%200==0 or frame is None:
                print(i,records[-1]['status'],flush=True)
    pd.DataFrame(attempts).to_csv(out/'sources.csv',index=False)
    for venue,parts in batches.items():
        grid=np.arange(START,END,STEP)
        a=pd.DataFrame(np.vstack(parts),columns=['open_ms','close','volume']).set_index('open_ms')
        b=a.reindex(grid)
        b.index=grid+STEP
        b.index.name='t'
        print(venue,'missing',b.close.isna().sum(),'zero',b.volume.eq(0).sum())
        b.to_csv(out/(venue+'.csv.gz'),compression={'method':'gzip','mtime':0})


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('cache',type=Path)
    args=p.parse_args()
    run(args.out,args.cache)
