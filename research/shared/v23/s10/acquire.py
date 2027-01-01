"""Public 5m OHLCV + taker-buy BTC only. No API keys, no orders."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
from pathlib import Path
import subprocess
from zipfile import ZipFile
import sys
import pandas as pd
import numpy as np

STEP = 300000
ROOT = 'https://data.binance.vision/data/'


def fetch(task):
    market, month = task
    family = 'spot' if market == 'spot' else 'futures/um'
    name = f'BTCUSDT-5m-{month}.zip'
    url = f'{ROOT}{family}/{'daily' if len(month)>7 else 'monthly'}/klines/BTCUSDT/5m/{name}'
    target = path/f'{market}-{name}'
    if not target.exists():
        subprocess.run(['curl','--retry','2','--max-time','35','-fsSL',url,'-o',str(target)+'.part'],check=True)
        Path(str(target)+'.part').rename(target)
    raw = target.read_bytes()
    with ZipFile(io.BytesIO(raw)) as z:
        table = pd.read_csv(z.open(name[:-3]+'csv'),header=None, dtype=str)
    if table.iat[0,0]=='open_time':
        table = table.iloc[1:]
    a = table.iloc[:,[0,4,5,6,9]].copy()
    a.columns = ['t','price','vol','end','buy']
    unit = 1000 if int(a.t.iat[0])>10**15 else 1
    a['t'] = pd.to_numeric(a.t)//unit + STEP
    assert (a.t*unit-1==pd.to_numeric(a.end)).all()
    a = a.drop(columns='end').astype({'price':float,'vol':float,'buy':float})
    assert np.isfinite(a).all().all() and a.price.gt(0).all() and a.vol.ge(0).all()
    assert a.buy.between(0,a.vol).all()
    start = pd.Timestamp(month,tz='UTC')
    stop = start+(pd.Timedelta(days=1) if len(month)>7 else pd.offsets.MonthBegin(1))
    np.testing.assert_array_equal(a.t,np.arange(start.value//10**6,stop.value//10**6,STEP)+STEP)
    print(market,month,len(a),flush=True)
    return a.set_index('t'),[market,month,url,len(a),sha256(raw).hexdigest()]


def months(first,last):
    return pd.period_range(first,last,freq='M').astype(str).tolist()


def build():
    train = months('2023-07','2024-12')
    tasks = [(m,s) for m in ['spot','perp'] for s in train]+[('spot',s) for s in months('2026-09','2026-11')+[f'2026-12-{i:02}' for i in range(1,16)]]
    with ThreadPoolExecutor(4) as pool:
        frames,refs = zip(*pool.map(fetch,tasks))
    pd.DataFrame(refs,columns=['market','month','url','rows','sha256']).to_csv(path/'sources.csv',index=False)
    n = len(train)
    for f,name in [(frames[:n],'spot'),(frames[n:n*2],'perp'),(frames[n*2:],'latest')]:
        a = pd.concat(f)
        assert a.index.is_unique and (np.diff(a.index)==STEP).all()
        cutoff = pd.Timestamp('2026-12-16' if name=='latest' else '2024-12-16',tz='UTC')
        a = a.loc[a.index<=cutoff.value//10**6]
        a.to_csv(path/f'{name}.csv.gz',float_format='%.8f',compression=dict(method='gzip',mtime=0))


if __name__=='__main__':
    path = Path(sys.argv[1])
    path.mkdir(exist_ok=True)
    build()
