"""Fetch pinned public UM monthly bars and retain only the three local windows + warm-up."""
import csv,io,zipfile,hashlib,subprocess,sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo
import datetime as dt
import pandas as pd


def get(url):
    return subprocess.check_output(['curl','--max-time','40','--retry','3','--retry-delay','2','-fsS',url])


def month(key):
    y,m = key
    name = f'BTCUSDT-5m-{y}-{m:02d}'
    url = f'https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/5m/{name}.zip'
    sha = get(url+'.CHECKSUM').decode().split()[0]
    buf = get(url)
    assert sha==hashlib.sha256(buf).hexdigest()
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        lines = z.read(name+'.csv').decode().splitlines()
    bars = []
    day = dt.date(y,m,1)
    while day.month==m:
        if dt.date(y,3,21)<=day<=dt.date(y,12,15):
            timestamp = dt.datetime.combine(day,dt.time(9,10),tzinfo=ZoneInfo('America/New_York'))
            ms = int(timestamp.timestamp()*1000)-300000
            bars.append((ms-36*300000,ms+24*300000))
        day += dt.timedelta(days=1)
    times = {i for a,b in bars for i in range(a,b+1,300000)}
    selected = [[int(r[0]),*map(float,r[1:6])] for r in csv.reader(lines)
                if r and r[0].isdigit() and int(r[0]) in times]
    assert len(set(r[0] for r in selected))==len(selected)
    return [url,sha,len(times),len(selected)],selected


if __name__=='__main__':
    out = Path(sys.argv[1])
    if out.exists() or not __debug__:
        raise RuntimeError('Choose a new folder and enable assertions')
    with ThreadPoolExecutor(3) as pool:
        items = list(pool.map(month,[(y,m) for y in range(2020,2025) for m in range(3,13)]))
    out.mkdir()
    pd.DataFrame([k for k,_ in items],columns=['url','sha256','requested','found']).to_csv(out/'sources.csv',index=False)
    df = pd.DataFrame([r for _,data in items for r in data],columns=list('tohlcv'))
    assert df.t.is_monotonic_increasing and df.t.is_unique
    df.to_csv(out/'ny.csv.gz',index=False,compression=dict(method='gzip',mtime=0))
    print(len(items),len(df))
