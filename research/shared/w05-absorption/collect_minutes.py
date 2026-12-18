"""Public market data only. Cache the two large OKX trade archives outside the repository."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
START = 1797379200000
M = 60000
STOP = START+2400*M
OKX = 'https://www.okx.com/cdn/okex/traderecords/trades/daily'
BN = 'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m'


def get(url):
    return subprocess.check_output(['curl','-fsSL','--retry','2','--max-time','120',url])


def okx(cache,sources):
    last = int(np.load(ROOT/'okx-minute.npz')['a'][-1,-1,2])
    pieces = []
    agg = dict(first_id='first',last_id='last',n='sum',o='first',h='max',l='min',c='last',v='sum',buy='sum')
    for day in (16,17):
        url = f'{OKX}/202612{day}/BTC-USDT-SWAP-trades-2026-12-{day}.zip'
        path = cache/f'{day}.zip'
        if not path.exists():
            path.write_bytes(get(url))
        sources.append(dict(url=url,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        with ZipFile(path) as z,z.open(z.namelist()[0]) as stream:
            ts = 0
            for part in pd.read_csv(stream,chunksize=400000):
                assert part.created_time.iloc[0]>=ts and part.created_time.is_monotonic_increasing
                ts = int(part.created_time.iloc[-1])
                p = part[part.created_time>=START].copy()
                if not len(p):
                    continue
                assert (p.instrument_name=='BTC-USDT-SWAP').all() and p.side.isin(['buy','sell']).all()
                assert p.trade_id.iloc[0]==last+1 and (np.diff(p.trade_id)==1).all()
                last = int(p.trade_id.iloc[-1])
                assert (p['size']>0).all() and (p.price>0).all()
                p['v'] = p['size']*.01
                p['buy'] = p.v.where(p.side=='buy',0)
                pieces.append(p.groupby((p.created_time//M)*M).agg(first_id=('trade_id','first'),
                    last_id=('trade_id','last'),n=('trade_id','size'),o=('price','first'),h=('price','max'),
                    l=('price','min'),c=('price','last'),v=('v','sum'),buy=('buy','sum')))
    out = pd.concat(pieces).groupby(level=0).agg(agg)
    np.testing.assert_array_equal(out.n,out.last_id-out.first_id+1)
    return out.rename_axis('t').reset_index()


def binance(sources):
    rows = []
    for start in range(START,STOP,800*M):
        url = BN+f'&startTime={start}&endTime={start+800*M-1}&limit=800'
        vals = json.loads(get(url))
        canonical = json.dumps(vals,separators=(',',':')).encode()
        sources.append(dict(url=url,sha256=hashlib.sha256(canonical).hexdigest()))
        assert all(int(r[6])==int(r[0])+M-1 for r in vals)
        rows.extend(vals)
    x = np.asarray(rows,float)
    result = pd.DataFrame(x[:,[0,8,1,2,3,4,5,9]],columns=['t','n','o','h','l','c','v','buy'])
    return result.assign(first_id=np.nan,last_id=np.nan)


def taker(k,sources):
    rows = []
    for t in range(START+1440*M,STOP,96*5*M):
        if k=='okx':
            url = ('https://www.okx.com/api/v5/rubik/stat/taker-volume-contract?instId=BTC-USDT-SWAP'
                    f'&period=5m&begin={t-5*M}&end={t+96*5*M-1}&limit=100')
            response = json.loads(get(url))
            assert response['code']=='0'
            vals = response['data'][::-1]
            rows.extend((int(ts),.01*(float(sell)+float(buy)),.01*float(buy))
                        for ts,sell,buy in vals if int(ts)>=t)
        else:
            url = BN.replace('interval=1m','interval=5m')+f'&startTime={t}&endTime={t+96*5*M-1}&limit=96'
            vals = json.loads(get(url))
            rows.extend((int(r[0]),float(r[5]),float(r[9])) for r in vals)
        sources.append(dict(url=url,sha256=hashlib.sha256(json.dumps(vals,separators=(',',':')).encode()).hexdigest()))
    frame = pd.DataFrame(rows,columns=['t','v','buy']).assign(venue=k)
    np.testing.assert_array_equal(frame.t,np.arange(START+1440*M,STOP,5*M))
    return frame


def main(cache,out):
    if out.exists() or not __debug__:
        raise RuntimeError('Use a fresh output directory and enable assertions')
    cache.mkdir(exist_ok=True,parents=True)
    sources,frames = [],[]
    for k,frame in [('bn',binance(sources)),('okx',okx(cache,sources))]:
        np.testing.assert_array_equal(frame.t,np.arange(START,STOP,M))
        assert (frame.n>0).all() and (frame.v>0).all() and frame.buy.between(0,frame.v).all()
        assert (frame.h>=frame[['o','c']].max(axis=1)).all() and (frame.l<=frame[['o','c']].min(axis=1)).all()
        print(k,len(frame),int(frame.n.sum()),flush=True)
        frames.append(frame.assign(venue=k))
    five = pd.concat([taker(k,sources) for k in ("bn","okx")])
    out.mkdir(parents=True)
    five.to_csv(out/"taker.csv",index=False,float_format="%.17g")
    pd.concat(frames,ignore_index=True).to_csv(out/'minutes.csv.gz',float_format='%.17g',index=False,
                                              compression=dict(method='gzip',mtime=0))
    (out/'sources.json').write_text(json.dumps(sources,indent=2)+'\n')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    args = p.parse_args()
    main(args.cache,args.output)
