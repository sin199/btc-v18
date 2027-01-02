"""Rebuild OKX taker inputs only. Cache large public ZIP files outside the repository."""
from pathlib import Path
from hashlib import sha256
import csv
import gzip
import io
import os
import subprocess
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ['B14_RESEARCH']) if 'B14_RESEARCH' in os.environ else HERE.parents[4]
START, STOP, STEP = 1797379200000, 1798820400000, 300000


def raw_file(cache, name, url):
    f = cache/name
    if not f.exists():
        body = subprocess.check_output(['curl','-q','-fsSL','--retry','1','--max-time','90',url])
        f.write_bytes(body)
    return f


def rebuild(cache, out):
    out.mkdir(exist_ok=True, parents=True)
    cache.mkdir(exist_ok=True, parents=True)
    exe = cache/'minute'
    src = ROOT/'shared/w05-absorption/minute.cpp'
    subprocess.run(['g++','-O2','-std=c++17',str(src),'-o',str(exe)],check=True)
    minutes, hashes = [], []
    for day in pd.date_range('2026-12-16','2027-01-01'):
        name = f'{day:%Y-%m-%d}.zip'
        url = ('https://www.okx.com/cdn/okex/traderecords/trades/daily/'
               f'{day:%Y%m%d}/BTC-USDT-SWAP-trades-{name}')
        f = raw_file(cache, name, url)
        digest = sha256(f.read_bytes()).hexdigest()
        with subprocess.Popen(['unzip','-p',str(f)],stdout=subprocess.PIPE) as p:
            raw = subprocess.check_output([str(exe)],stdin=p.stdout)
            assert p.wait()==0
        m = pd.read_csv(io.BytesIO(raw), names='open_ms first_id last_id trades open high low close sats buy_sats ok'.split())
        assert len(m)==1440 and m.ok.eq(1).all()
        hashes.append((url,digest,m.trades.sum()))
        minutes.append(m)
    m = pd.concat(minutes,ignore_index=True)
    assert m.open_ms.diff().dropna().eq(60000).all()
    assert m.first_id.iloc[1:].eq(m.last_id.shift(1).iloc[1:]+1).all()
    assert m.trades.eq(m.last_id-m.first_id+1).all()
    m = m[m.open_ms>=START]
    bars = m.groupby(m.open_ms//STEP).agg(
        dict(open_ms='first',first_id='first',last_id='last',trades='sum',
             open='first',high='max',low='min',close='last',sats='sum',buy_sats='sum'))
    assert np.array_equal(bars.open_ms,np.arange(START, STOP-4*STEP,STEP))
    bars.to_csv(out/'okx-tape.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    with (out/'okx-sources.csv').open('w',newline='') as f:
        wr = csv.writer(f,lineterminator='\n')
        wr.writerow(['url','sha256','trades'])
        wr.writerows(hashes)
    # The daily file ends at UTC 16:00. Take the remaining 20 minutes from Rubik.
    # The exact response also contains a matching overlap to test units and clock.
    t = 1798804800000
    url = ('https://www.okx.com/api/v5/rubik/stat/taker-volume-contract?instId=BTC-USDT-SWAP'
           f'&period=5m&begin={t-1}&end={STOP-1}&limit=100')
    if (HERE/'okx-rubik.json').exists():
        body = (HERE/'okx-rubik.json').read_bytes()
    else:
        body = raw_file(cache,f'{t}.json',url).read_bytes()
    (out/'okx-rubik.json').write_bytes(body)


if __name__ == '__main__':
    rebuild(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
