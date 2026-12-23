"""Validate official public Binance BTCUSDT spot klines. Times are five-minute closes."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
ROOT = 'https://data.binance.vision/data/spot/'
STEP = 300000


def jobs():
    for kind,start,end,freq,fmt in [
        ('monthly','2020-02-01','2026-11-01','MS','%Y-%m'),
        ('daily','2026-12-01','2026-12-15','D','%Y-%m-%d')
    ]:
        for dt in pd.date_range(start,end,freq=freq,tz='UTC'):
            name = f'BTCUSDT-5m-{dt.strftime(fmt)}.zip'
            count = (dt.days_in_month if kind=='monthly' else 1)*288
            yield ROOT+kind+'/klines/BTCUSDT/5m/'+name, int(dt.timestamp())*1000,count


def get(cache,url):
    dst = cache/url.split('/')[-1]
    if not dst.exists():
        data = subprocess.check_output(['curl','-fsS','--retry','3','--max-time','40',url])
        dst.write_bytes(data)
    return dst.read_bytes()


def parse(cache,item):
    url,begin,count = item
    file = url.split('/')[-1]
    raw = get(cache,url)
    digest = sha256(raw).hexdigest()
    assert get(cache,url+'.CHECKSUM').decode().split()==[digest,file],url
    with ZipFile(BytesIO(raw)) as z:
        assert z.namelist()==[file[:-4]+'.csv']
        buf = z.read(z.namelist()[0])
    df = pd.read_csv(BytesIO(buf),header=None,skiprows=int(not buf[:1].isdigit()),
                     usecols=[0,1,2,3,4,5,6,9],float_precision='round_trip')
    df.columns = ['t','open','high','low','close','volume','through','buy']
    factor = 1000 if df.t.iat[0]>10**14 else 1
    assert df.t.is_unique and df.t.is_monotonic_increasing
    assert df.t.mod(STEP*factor).eq(0).all()
    complete = df.through.eq(df.t+STEP*factor-1).to_numpy()
    df.t = df.t//factor
    assert df.t.between(begin,begin+(count-1)*STEP).all() and len(df)<=count
    df.t += STEP
    df = df.drop(columns='through').set_index('t')
    assert np.isfinite(df.values).all()
    ohlc = df[['open','high','low','close']]
    assert df.low.gt(0).all() and df.low.eq(ohlc.min(axis=1)).all() and df.high.eq(ohlc.max(axis=1)).all()
    good = complete&(df.volume>0)&(df.buy>=0)&(df.buy<=df.volume)
    df.loc[~good,:] = np.nan
    return dict(url=url,official_sha256=digest,unit='us' if factor==1000 else 'ms',
                rows=len(df),bad_close=int(sum(~complete)),missing=count-len(df),invalid=int((~good).sum())),df


def load(cache,out=None):
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(6) as pool:
        log,frames = zip(*pool.map(lambda job:parse(cache,job),jobs()))
    sources = pd.DataFrame(log)
    if out is not None:
        sources.to_csv(out,index=False)
    else:
        pd.testing.assert_frame_equal(sources,pd.read_csv(HERE/'spot.csv'))
    print('validated archives',len(log),sources[['rows','missing','invalid']].sum().to_dict(),flush=True)
    return pd.concat(frames,verify_integrity=True)


if __name__=='__main__':
    load(Path(sys.argv[1]),Path(sys.argv[2]))
