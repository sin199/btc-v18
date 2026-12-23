"""Pin native BTCUSDC perpetual minutes, bars and funding rows from official archives."""
from pathlib import Path
import sys,subprocess,json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from zipfile import ZipFile
from io import BytesIO

import numpy as np
import pandas as pd

BASE = 'https://data.binance.vision/data/futures/um/'
DEC = ('https://www.binance.com/fapi/v1/fundingRate?symbol=BTCUSDC'
       '&startTime=1796083199000&endTime=1797984001000&limit=100')
BEGIN,END = 1725148800000,1797984000000
MIN = 60000


def jobs():
    for date in pd.date_range('2024-09-01','2026-11-01',freq='MS'):
        month = date.strftime('%Y-%m')
        for n in (1,5):
            yield f'monthly/klines/BTCUSDC/{n}m/BTCUSDC-{n}m-{month}.zip',n
        yield f'monthly/fundingRate/BTCUSDC/BTCUSDC-fundingRate-{month}.zip',0
    for date in pd.date_range('2026-12-01','2026-12-22'):
        for n in (1,5):
            yield f'daily/klines/BTCUSDC/{n}m/BTCUSDC-{n}m-{date.date()}.zip',n


def get(cache,url,name):
    f = cache/name
    if not f.exists():
        payload = subprocess.check_output(['curl','-fsS','--retry','2','--max-time','35',url])
        f.write_bytes(payload)
    return f.read_bytes()


def parse(cache,item):
    rel,n = item
    file = rel.split('/')[-1]
    body = get(cache,BASE+rel,file)
    digest = sha256(body).hexdigest()
    assert get(cache,BASE+rel+'.CHECKSUM',file+'.CHECKSUM').decode().split()==[digest,file]
    with ZipFile(BytesIO(body)) as z:
        assert z.namelist()==[file[:-4]+'.csv']
        a = pd.read_csv(BytesIO(z.read(z.namelist()[0])),float_precision='round_trip')
    meta = dict(source=BASE+rel,kind=n,rows=len(a),sha256=digest,official=True)
    if n:
        assert (a.close_time==a.open_time+n*MIN-1).all()
        return meta,a[['open_time','open','high','low','close','volume']]
    assert a.funding_interval_hours.eq(8).all()
    a['mark'] = np.nan
    return meta,a[['calc_time','last_funding_rate','mark']]


def grid(parts,n):
    f = pd.concat(parts,ignore_index=True).set_index('open_time')
    assert f.index.is_unique and f.index.min()>=BEGIN and f.index.max()<END
    assert (f.index%(n*MIN)==0).all()
    x = f.reindex(np.arange(BEGIN,END,n*MIN)).values
    scale = np.array([1e4]*4+[1e6])
    scaled = np.nan_to_num(x,nan=0)*scale
    assert np.isfinite(scaled).all()
    assert abs(scaled-np.rint(scaled)).max()<1.e-4
    return np.rint(scaled).astype('<i8')


def valid(a):
    o,h,l,c,v = a.T
    return (l>0)&(v>0)&(l<=np.minimum(o,c))&(h>=np.maximum(o,c))


def run(cache,out):
    cache.mkdir(exist_ok=True,parents=True)
    groups,records = {1:[],5:[],0:[]},[]
    with ThreadPoolExecutor(6) as pool:
        for record,f in pool.map(lambda arg:parse(cache,arg),jobs()):
            records.append(record)
            groups[record['kind']].append(f)
    raw = get(cache,DEC,'dec.json')
    rates = json.loads(raw)
    assert all(r['symbol']=='BTCUSDC' for r in rates)
    records.append(dict(source=DEC,kind=0,rows=len(rates),sha256=sha256(raw).hexdigest(),official=False))
    groups[0].append(pd.DataFrame([dict(calc_time=int(r['fundingTime']),last_funding_rate=float(r['fundingRate']),
                                        mark=float(r['markPrice'])) for r in rates]))
    funding = pd.concat(groups[0],ignore_index=True)
    funding['stamp'] = np.rint(funding.calc_time/28800000).astype('int64')*28800000
    assert (funding.stamp-funding.calc_time).abs().max()<=1000
    funding = funding.sort_values('stamp')
    np.testing.assert_array_equal(funding.stamp,np.arange(BEGIN,END+1,28800000))
    assert np.isfinite(funding.last_funding_rate).all()
    one,five = grid(groups[1],1),grid(groups[5],5)
    blocks = one.reshape(-1,5,5)
    agg = np.c_[blocks[:,0,0],blocks[:,:,1].max(1),blocks[:,:,2].min(1),blocks[:,-1,3],blocks[:,:,4].sum(1)]
    diff = (agg!=five).any(1)
    invalid = ~(valid(five)&valid(one).reshape(-1,5).all(1))
    bad = diff|invalid
    print(len(records),'inputs',len(one),'minutes',len(five),'bars',len(funding),'payments',
          int(diff.sum()),'different',int(invalid.sum()),'invalid',int(bad.sum()),'excluded')
    reasons = pd.DataFrame(dict(t=np.arange(BEGIN,END,300000),mismatch=diff,invalid=invalid))
    out.mkdir(exist_ok=False)
    pd.DataFrame(records).to_csv(out/'sources.csv',index=False)
    reasons[bad].to_csv(out/'excluded.csv',index=False)
    funding.to_csv(out/'funding.csv',index=False)
    np.savez_compressed(out/'bars.npz',one=one,five=five,good=~bad)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
