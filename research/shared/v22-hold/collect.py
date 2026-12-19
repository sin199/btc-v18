"""Closed public candles only. Store the unmodified JSON responses and their hashes."""
import csv
import gzip
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

START = 1797379200000  # Dec 16 00:00 UTC
STOP = START+3*86400000
M = 60000


def one(spec):
    k,kind,mins,source = spec
    step = mins*M
    end = STOP
    manifest = []
    while end>START:
        count = min((end-START)//step,300 if k=='okx' else 1000)
        bar = str(mins)+'m' if mins<60 else '1h'
        if k=='bn':
            host = 'https://fapi.binance.com/fapi/v1/'
            path = dict(swap='klines?symbol',idx='indexPriceKlines?pair',mark='markPriceKlines?symbol',
                        spot='klines?symbol')[kind]
            if kind=='spot':
                host = 'https://data-api.binance.vision/api/v3/'
            url = f'{host}{path}=BTCUSDT&interval={bar}&endTime={end-1}&limit={count}'
        else:
            typ = dict(swap='candles?instId=BTC-USDT-SWAP',idx='index-candles?instId=BTC-USDT',
                       mark='mark-price-candles?instId=BTC-USDT-SWAP')[kind]
            url = f'https://www.okx.com/api/v5/market/history-{typ}&bar={bar}&after={end}&limit={count}'
        filename = f'{k}-{kind}-{mins}-{end}.json.gz'
        dst = source/filename
        blob = gzip.decompress(dst.read_bytes()) if dst.exists() else subprocess.check_output(
            ['curl','-fsS','--max-time','35','--retry','3',url])
        a = json.loads(blob)
        rows = a if k=='bn' else a['data'][::-1]
        assert k=='bn' or (a['code']=='0' and all(r[-1]=='1' for r in rows))
        assert [int(r[0]) for r in rows]==list(range(end-count*step,end,step))
        if k=='bn':
            assert all(int(r[0])+step==int(r[6])+1 for r in rows)
        dst.write_bytes(gzip.compress(blob,mtime=0))
        manifest.append([k,kind,mins,end,count,filename,url,sha256(blob).hexdigest()])
        end -= count*step
        time.sleep(.18)
    print(k,kind,mins,len(manifest),flush=True)
    return manifest


if __name__=='__main__':
    assert __debug__ and time.time()*1000>STOP
    src = Path(sys.argv[1])
    src.mkdir(parents=True,exist_ok=True)
    tasks = [(k,name,m,src) for name,m in [('swap',1),('swap',5),('idx',5),('mark',5)]
             for k in ['bn','okx']]+[('bn','spot',60,src)]
    with ThreadPoolExecutor(3) as pool:
        groups = list(pool.map(one,tasks))
    with (src/'sources.csv').open('w') as f:
        w = csv.writer(f,lineterminator='\n')
        w.writerow(['venue','kind','minutes','end','count','file','url','sha256'])
        for part in groups:
            w.writerows(part)
