from pathlib import Path
import concurrent.futures,subprocess
from zipfile import ZipFile
from hashlib import sha256
import csv,json
import time
import sys

TMP=Path(sys.argv[1])
TMP.mkdir(exist_ok=True,parents=True)
T=1765843200000
M=60000
END=T+367*86400000+40*M
base='https://data.binance.vision/data/futures/um'


def raw(url,name):
    path=TMP/name
    if not path.exists():
        blob=subprocess.check_output(['curl','-fsSL','--retry','3','--max-time','45',url])
        path.write_bytes(blob)
    return path.read_bytes()


def get(tag):
    freq='monthly' if len(tag)==7 else 'daily'
    url=f'{base}/{freq}/klines/BTCUSDT/1m/BTCUSDT-1m-{tag}.zip'
    blob=raw(url,tag+'.zip')
    check=raw(url+'.CHECKSUM',tag+'.CHECKSUM').decode().split()[0]
    assert sha256(blob).hexdigest()==check
    with ZipFile(TMP/(tag+'.zip')) as z:
        assert z.testzip() is None
    print(tag,len(blob),flush=True)
    return (url,tag+'.zip',check)


def tail(k):
    end=END
    first=T+(365*1440+2090)*M
    result=[]
    while end>first:
        if k=='bn':
            url=f'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&endTime={end-1}&limit=1000'
        else:
            url=f'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=1m&after={end}&limit=300'
        name=f'{k}-{end}.json'
        blob=raw(url,name)
        data=json.loads(blob)
        rows=data if k=='bn' else data['data'][::-1]
        assert [int(r[0]) for r in rows]==list(range(end-len(rows)*M,end,M)) and rows
        if k=='okx':
            assert all(r[-1]=='1' for r in rows)
        result.append((url,name,sha256(blob).hexdigest()))
        end=int(rows[0][0])
        time.sleep(.1)
    return result


if __name__=='__main__':
    labels=['2025-12']+[f'2026-{m:02d}' for m in range(1,12)]+[f'2026-12-{d:02d}' for d in range(1,16)]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        rows=list(pool.map(get,labels))
    rows+=tail('bn')+tail('okx')
    for i in (8330,65784):
        end=T+(i+1)*5*M
        url=f"https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=1m&after={end}&limit=5"
        name=f"gap-{i}.json"
        blob=raw(url,name)
        rows.append((url,name,sha256(blob).hexdigest()))
    with (TMP/'sources.csv').open('w') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['url','file','sha256'])
        w.writerows(rows)
