"""Read only official public USD-M perpetual five-minute archives."""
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
SYMBOLS = ['ETHUSDT','SOLUSDT','XRPUSDT']
ROOT = 'https://data.binance.vision/data/futures/um/'
STEP = 300000


def sources():
    for symbol in SYMBOLS:
        for period, freq, start, end, fmt in [
            ('monthly','MS','2021-12-01','2026-11-01','%Y-%m'),
            ('daily','D','2026-12-01','2026-12-15','%Y-%m-%d')
        ]:
            for dt in pd.date_range(start,end,freq=freq,tz='UTC'):
                file = f'{symbol}-5m-{dt.strftime(fmt)}.zip'
                url = f'{ROOT}{period}/klines/{symbol}/5m/{file}'
                yield symbol, url, int(dt.timestamp()*1000), (dt.days_in_month if freq=='MS' else 1)*288


def get(cache,url):
    p = cache/url.split('/')[-1]
    if not p.exists():
        raw = subprocess.check_output(['curl','-fsS','--max-time','35','--retry','3',url])
        p.write_bytes(raw)
    return p.read_bytes()


def parse(cache, job):
    symbol,url,first,expected = job
    name = url.split('/')[-1]
    raw = get(cache,url)
    digest = sha256(raw).hexdigest()
    assert get(cache,url+'.CHECKSUM').decode().split()==[digest,name], url
    with ZipFile(BytesIO(raw)) as z:
        assert z.namelist()==[name[:-4]+'.csv']
        csv = z.read(z.namelist()[0])
    frame = pd.read_csv(BytesIO(csv),header=None,skiprows=int(csv.startswith(b'open_time')),
                        usecols=[0,4,5,6,9],float_precision='round_trip')
    frame.columns = ['t','price','volume','end','buy']
    assert frame.t.is_monotonic_increasing and frame.t.is_unique
    assert frame.t.between(first,first+STEP*(expected-1)).all() and frame.t.mod(STEP).eq(0).all()
    assert (frame.end==frame.t+STEP-1).all() and np.isfinite(frame.values).all()
    assert frame.price.gt(0).all() and frame.volume.ge(0).all()
    good = frame.buy.between(0,frame.volume)
    frame.loc[~good,['price','volume','buy']] = np.nan
    frame.t += STEP
    info = dict(symbol=symbol,url=url,verified_sha256=digest,rows=len(frame),missing=expected-len(frame),
                invalid=int(sum(~good)),first_open=first)
    return info,frame.drop(columns='end').set_index('t')


def load(cache, out=None):
    cache.mkdir(parents=True,exist_ok=True)
    frames = {s:[] for s in SYMBOLS}
    records = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for info,frame in pool.map(lambda j: parse(cache,j),sources()):
            frames[info['symbol']].append(frame)
            records.append(info)
            if len(records)%25==0:
                print('checked',len(records),flush=True)
    table = pd.DataFrame(records)
    if out is not None:
        table.to_csv(out,index=False)
    else:
        pd.testing.assert_frame_equal(table,pd.read_csv(HERE/'sources.csv'))
    print(table.groupby('symbol')[['rows','missing','invalid']].sum(),flush=True)
    return {s:pd.concat(f,verify_integrity=True) for s,f in frames.items()}


if __name__=='__main__':
    load(Path(sys.argv[1]),Path(sys.argv[2]))
