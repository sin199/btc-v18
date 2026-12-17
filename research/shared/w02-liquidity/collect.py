"""Reconstruct W02 four-hour inputs. Only public market data is requested."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
from zipfile import ZipFile
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
T = 1765843200000
DAY = 86400000
STEP = DAY//6
START = T+183*DAY
END = T+365*DAY
GRID = np.arange(START,END,STEP)
OKX = 'https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-history'
BINANCE = 'https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/'


def fetch(url):
    return subprocess.check_output(['curl','--max-time','30','-fsS','--retry','3',url])


def okx(out):
    rows = []
    for a in GRID[::90]:
        b = min(END,a+90*STEP)
        url = f'{OKX}?instId=BTC-USDT-SWAP&period=4H&begin={a-1}&end={b-1}&limit=100'
        data = json.loads(fetch(url))
        assert data['code']=='0',data['msg']
        batch = sorted((int(ts),float(n),float(q)) for ts,n,q,_ in data['data'] if a<=int(ts)<b)
        np.testing.assert_array_equal([x[0] for x in batch],np.arange(a,b,STEP))
        rows.extend(batch)
        time.sleep(.2)
    t,n,qty = np.array(rows).T
    np.testing.assert_array_equal(t,GRID)
    np.testing.assert_allclose(n*.01,qty,atol=1e-8,rtol=0)
    assert (qty>0).all()
    daily = pd.read_csv(ROOT/'codex-b/data/okx-daily-oi.csv')
    # Daily series begins at UTC 16:00. Compare to the last 4h block of each full local day.
    use = daily[(daily.ts_ms>=START)&(daily.ts_ms+DAY<=END)]
    assert len(use)==181
    ref = pd.Series(qty,index=GRID)
    audit = use[['ts_ms','btc']].copy()
    audit['same_ts'] = ref.loc[use.ts_ms].values
    audit['last_4h'] = ref.loc[use.ts_ms+5*STEP].values
    audit['check'] = np.select([abs(audit.btc-audit.same_ts)<1e-7,abs(audit.btc-audit.last_4h)<1e-7],
                                ['same','last'],default='conflict')
    print('OKX',audit.check.value_counts().to_dict())
    audit.to_csv(out/'okx-daily.csv',index=False,float_format='%.15g')
    bad = use.loc[audit.check=='conflict','ts_ms']+5*STEP
    return qty,~np.isin(GRID,bad)


def bn(cache,out):
    original = pd.read_csv(ROOT/'micro.csv').oi.to_numpy()[183*288:]
    sources,parts = [],[]
    for j in range(182):
        stamp = pd.Timestamp(START+j*DAY,unit='ms')
        filename = f'BTCUSDT-metrics-{stamp.date()}.zip'
        file = cache/filename
        if not file.exists():
            file.write_bytes(fetch(BINANCE+filename))
        with ZipFile(file) as z:
            frame = pd.read_csv(z.open(z.namelist()[0]))
        assert (frame.symbol=='BTCUSDT').all()
        index = pd.to_datetime(frame.create_time)
        x = pd.Series(frame.sum_open_interest.to_numpy(),index=index).sort_index()
        np.testing.assert_array_equal(x.index,pd.date_range(stamp,periods=288,freq='5min'))
        sources.append(dict(day=str(stamp.date()),sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
        parts.append(x.values)
    data = np.concatenate(parts)
    assert np.isfinite(data).all() and (data>=0).all() and (data[::48]>0).all()
    t = np.arange(START,END,300000)
    bad = ~np.isclose(original,data,atol=1e-7,rtol=0)
    follows = np.isclose(original,np.r_[data[1:],np.nan],atol=1e-7,rtol=0)
    rows = pd.DataFrame(dict(ts_ms=t,archived=original,official=data,next_equal=follows))
    rows.loc[bad].to_csv(out/'bn-diff.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    print('Binance discrepancies',bad.sum(),'incl. missing',np.isnan(original).sum())
    summary = pd.DataFrame(sources)
    for key,cond in [('diff',bad),('next_equal',bad&follows),('missing',np.isnan(original))]:
        summary[key] = cond.reshape(-1,288).sum(1)
    summary.to_csv(out/'bn-days.csv',index=False)
    return data[::48]


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cache',type=Path,required=True)
    args = parser.parse_args()
    if not __debug__ or args.output.exists():
        raise RuntimeError('Enable assertions and use a new output path')
    args.cache.mkdir(parents=True,exist_ok=True)
    args.output.mkdir(parents=True)
    qty,ok = okx(args.output)
    table = pd.DataFrame(dict(ts_ms=GRID,bn_btc=bn(args.cache,args.output),okx_btc=qty,okx_ok=ok))
    table.to_csv(args.output/'oi.csv',index=False,float_format='%.15g')
    print('saved',len(table),'4h rows per exchange')
