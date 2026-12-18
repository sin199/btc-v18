"""Optional public historical replication tape, no authentication or trade endpoints."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile
import argparse
from reconcile import reconcile
import hashlib
import json
import subprocess
import time
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
START,STOP = 1734307200000,1765843200000
F,DAY = 300000,86400000
BN = 'https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/5m/'
OK = 'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=5m&limit=288&after='
FIELDS = ['t','o','h','l','c','v','quote']


def get(cache,key,url):
    path = cache/key
    if not path.exists():
        for count in range(5):
            raw = subprocess.run(['curl','--max-time','35','-fsSL',url],stdout=subprocess.PIPE)
            if raw.returncode==0 and raw.stdout:
                if not key.endswith('.json') or json.loads(raw.stdout).get('code')=='0':
                    path.write_bytes(raw.stdout)
                    break
            time.sleep(2**count)
    return path


def source(url,path,a,k):
    return dict(venue=k,url=url,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                first=int(a[0,0]),last=int(a[-1,0]),rows=len(a))


def binance(cache):
    for month in pd.period_range('2024-12','2025-12',freq='M'):
        key = f'BTCUSDT-5m-{month}.zip'
        u = BN+key
        digest = get(cache,key+'.CHECKSUM',u+'.CHECKSUM').read_text().split()[0]
        path = get(cache,key,u)
        assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
        with ZipFile(path) as z:
            assert len(z.namelist())==1
            frame = pd.read_csv(z.open(z.namelist()[0]),header=None,dtype=str)
        if not frame.iloc[0,0].isdigit():
            assert frame.iloc[0,0]=='open_time'
            frame = frame.iloc[1:]
        x = frame.to_numpy(float)
        np.testing.assert_array_equal(x[:,6],x[:,0]+F-1)
        assert np.all(np.diff(x[:,0])==F) and len(x)==month.days_in_month*288
        a = x[:,[0,1,2,3,4,5,7]]
        yield a,source(u,path,a,'bn')


def okx(cache,day):
    url = OK+str(day+DAY)
    time.sleep(.25)
    path = get(cache,'okx-'+str(day)+'.json',url)
    raw = json.loads(path.read_bytes())
    assert raw['code']=='0' and all(r[-1]=='1' for r in raw['data'])
    x = np.asarray(raw['data'][::-1],float)
    np.testing.assert_array_equal(x[:,0],np.arange(day,day+DAY,F))
    np.testing.assert_allclose(x[:,5]*.01,x[:,6],atol=1e-7,rtol=0)
    a = x[:,[0,1,2,3,4,6,7]]
    return a,source(url,path,a,'okx')


def check(x):
    t,o,h,l,c,v,q = x.T
    assert x.shape[1]==7 and np.isfinite(x).all() and (x[:,:5]>0).all() and (v>=0).all()
    assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
    traded = v>0
    assert ((q>0)==traded).all() and (h[~traded]==l[~traded]).all()
    avg = q[traded]/v[traded]
    assert (avg>=l[traded]-.01).all() and (avg<=h[traded]+.01).all()
    assert (np.diff(t)==F).all()


def collect(dest,cache):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use an unused output folder and enable assertions')
    assert STOP-START==365*DAY
    cache.mkdir(parents=True,exist_ok=True)
    sources,results = [],[]
    with ThreadPoolExecutor(3) as pool:
        future = [pool.submit(okx,cache,t) for t in range(START,STOP+DAY,DAY)]
        for k,samples,file,width in [('bn',binance(cache),'binance.bin',10),
                   ('okx',(f.result() for f in future),'okx.bin',9)]:
            arrays = []
            for index,(a,s) in enumerate(samples):
                arrays.append(a)
                sources.append(s)
                if index%60==0:
                    print(k,index+1,flush=True)
            x = np.vstack(arrays)
            check(x)
            old = np.fromfile(ROOT/file,'<f8').reshape(-1,width)
            overlap = x[(x[:,0]>=STOP)&(x[:,0]<STOP+DAY)]
            np.testing.assert_allclose(overlap,old[:288,:7],rtol=1e-10,atol=1e-6)
            sliced = x[(x[:,0]>=START)&(x[:,0]<STOP)]
            if k=='bn':
                sliced,changes = reconcile(cache,x,sources,get,source,START,STOP,F,DAY,FIELDS)
                check(sliced)
            np.testing.assert_array_equal(sliced[:,0],np.arange(START,STOP,F))
            results.append(pd.DataFrame(sliced,columns=FIELDS).assign(venue=k))
            print(k,len(sliced),'closed bars and overlap checked',flush=True)
    dest.mkdir(parents=True)
    pd.concat(results).to_csv(dest/'earlier.csv.gz',index=False,float_format='%.17g',
                              compression={'method':'gzip','mtime':0})
    changes.to_csv(dest/'changes.csv',index=False,float_format='%.17g')
    pd.DataFrame(sources).to_csv(dest/'sources.csv',index=False)


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cache',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    args = ap.parse_args()
    collect(args.output,args.cache)
