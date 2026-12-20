"""Public Binance BTCUSDT perpetual OHLCV calendar slices. No API credentials."""
import sys,hashlib,zipfile,csv,io,subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pandas as pd


def month(pair):
    y,m=pair
    name=f'BTCUSDT-5m-{y}-{m:02d}'
    url='https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/5m/'+name+'.zip'
    def get(path):
        return subprocess.check_output(['curl','-fsS','--max-time','45','--retry','3','--retry-delay','2',path])
    data=get(url)
    sha=hashlib.sha256(data).hexdigest()
    assert get(url+'.CHECKSUM').decode().split()[0]==sha
    dates=pd.date_range(f'{y}-01-01 09:10',f'{y}-03-20 09:10',tz='America/New_York')
    ticks={x.value//10**6+300000*k for x in dates if x.month==m for k in range(-25,12)}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        rows=csv.reader(io.StringIO(z.read(name+'.csv').decode()))
        bars=[[int(row[0]),*map(float,row[1:6])] for row in rows if row and row[0].isdigit() and int(row[0]) in ticks]
    assert len(set(row[0] for row in bars))==len(bars)
    return [url,sha,len(ticks),len(bars)],bars


if __name__=='__main__':
    out=Path(sys.argv[1])
    if not __debug__ or out.exists(): raise ValueError('Need fresh path and assertions')
    with ThreadPoolExecutor(3) as pool:
        data=list(pool.map(month,[(y,m) for y in range(2020,2027) for m in (1,2,3)]))
    out.mkdir()
    df=pd.DataFrame([r for _,rows in data for r in rows],columns=list('tohlcv'))
    assert df.t.is_monotonic_increasing and df.t.is_unique
    df.to_csv(out/'bars.csv.gz',index=False,compression=dict(method='gzip',mtime=0))
    pd.DataFrame([r for r,_ in data],columns=['url','sha256','requested','found']).to_csv(out/'sources.csv',index=False)
    print(len(data),len(df))
