"""Optional reconstruction of the pre-sample price history via public endpoints."""
import concurrent.futures
import csv
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import time
import sys

STEP = 300_000
BASE = 1765843200000
START = BASE - 95*86400000
END = BASE + 86400000


def download(task):
    k, field = task
    if k == 'bn':
        key = 'indexPriceKlines?pair' if field == 'index' else 'markPriceKlines?symbol'
        url = f'https://fapi.binance.com/fapi/v1/{key}=BTCUSDT&interval=5m&limit=1500&endTime='
    else:
        key = 'index-candles?instId=BTC-USDT' if field == 'index' else 'mark-price-candles?instId=BTC-USDT-SWAP'
        url = f'https://www.okx.com/api/v5/market/history-{key}&bar=5m&limit=300&after='
    series, log = {}, []
    end = END
    while end > START:
        link = url+str(end-int(k=='bn'))
        cache = TMP / f'{k}-{field}-{end}.json'
        for retry in range(6):
            try:
                blob = cache.read_bytes() if cache.exists() else subprocess.check_output(
                    ['curl','-fsS','--max-time','20',link])
                reply = json.loads(blob)
                rows = reply if k=='bn' else reply['data']
                assert len(rows) and (k=='bn' or all(r[-1]=='1' for r in rows))
                prices = {int(r[0]): r[4] for r in rows}
                assert len(rows)==len(prices) and sorted(prices)==list(range(end-STEP*len(rows),end,STEP))
                cache.write_bytes(blob)
                break
            except Exception:
                if retry == 5:
                    print('failure',link,flush=True)
                    raise
                time.sleep(retry+1)
        log.append([link,len(rows),hashlib.sha256(blob).hexdigest()])
        series.update(prices)
        end = min(prices)
        if len(log)%15==0:
            print(task,len(series),flush=True)
        time.sleep(.18)
    return series, log


if __name__=='__main__':
    TMP, OUT = map(Path,sys.argv[1:3])
    for d in (TMP,OUT):
        d.mkdir(exist_ok=True,parents=True)
    tasks = [(k,f) for k in ['bn','okx'] for f in ['index','mark']]
    with concurrent.futures.ThreadPoolExecutor(4) as workers:
        parts = dict(zip(tasks,workers.map(download,tasks)))
    content = ['t,index,mark,venue']
    with (OUT/'requests.csv').open('w',newline='') as f:
        writer = csv.writer(f,lineterminator='\n')
        writer.writerow(['url','count','raw_sha256'])
        for prices, log in parts.values():
            writer.writerows(log)
    for k in ['bn','okx']:
        ix, mark = (parts[k,f][0] for f in ['index','mark'])
        content += [f'{t},{ix[t]},{mark[t]},{k}' for t in range(START,END,STEP)]
    (OUT/'warm.csv.gz').write_bytes(gzip.compress(('\n'.join(content)+'\n').encode(),mtime=0))
