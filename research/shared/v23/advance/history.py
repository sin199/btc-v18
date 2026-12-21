"""Fetch the 365 days preceding W11, plus a one-day overlap. Public candles only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
import time
from urllib.error import URLError
from zipfile import ZipFile

from model import EARLIER, END, STEP, np, pd
import evidence  # make the pinned minute archive client available
from collect import fetch

DAY = 288*STEP
START = int(pd.Timestamp('2023-12-17', tz='UTC').timestamp()*1000)
STOP = START+END*STEP
BN = 'https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/5m/'
OK = 'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=5m'
FIELDS = ['t','o','h','l','c','v','quote']


def hashof(raw):
    return hashlib.sha256(raw).hexdigest()


def cached(cache, url):
    file = cache/hashof(url.encode())
    if file.exists():
        return file.read_bytes()
    time.sleep(.32)
    raw = fetch(url)
    file.write_bytes(raw)
    return raw


def get(cache, job):
    venue,key = job
    attempts = []
    if venue == 'okx':
        urls = [f'{OK}&limit=288&after={key+DAY}',f'{OK}&after={key+DAY}&limit=300',
                f'{OK}&limit=300&after={key+DAY+6*STEP}']
    else:
        urls = [BN+f'BTCUSDT-5m-{key}.zip']
    for url in urls:
        note = dict(venue=venue,key=str(key),url=url,sha256='',official='',rows=0,status='ok')
        attempts.append(note)
        try:
            raw = cached(cache,url)
            note['sha256'] = hashof(raw)
            if venue == 'okx':
                doc = json.loads(raw)
                assert doc['code']=='0' and all(r[8]=='1' for r in doc['data'])
                x = np.asarray(doc['data'][::-1],float)
                x = x[(x[:,0]>=key)&(x[:,0]<key+DAY)]
                assert np.array_equal(x[:,0],np.arange(key,key+DAY,STEP))
                assert np.allclose(x[:,5]*.01,x[:,6],rtol=0,atol=1e-7)
                x = x[:,[0,1,2,3,4,6,7]]
            else:
                official = cached(cache,url+'.CHECKSUM').decode().split()[0]
                assert official == note['sha256']
                note['official'] = official
                with ZipFile(io.BytesIO(raw)) as z:
                    frame = pd.read_csv(z.open(f'BTCUSDT-5m-{key}.csv'),header=None,dtype=str)
                if frame.iloc[0,0]=='open_time':
                    frame = frame.iloc[1:]
                x = frame.to_numpy(float)
                assert len(x)==key.days_in_month*288 and (np.diff(x[:,0])==STEP).all()
                assert (x[:,6]==x[:,0]+STEP-1).all()
                x = x[:,[0,1,2,3,4,5,7]]
            note['rows'] = len(x)
            return attempts, x
        except (URLError,TimeoutError,AssertionError,IndexError,ValueError,KeyError) as e:
            note['status'] = type(e).__name__ + ' ' + str(e)[:90]
    return attempts, None


def run(out,cache):
    cache.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=False)
    jobs = [('bn',p) for p in pd.period_range('2023-12','2024-12',freq='M')]
    jobs += [('okx',d) for d in range(START,STOP+DAY,DAY)]
    records, batch = [], {'bn':[], 'okx':[]}
    with ThreadPoolExecutor(4) as pool:
        for n,(notes,x) in enumerate(pool.map(lambda job:get(cache,job),jobs)):
            records.extend(notes)
            if x is not None:
                batch[notes[-1]['venue']].append(x)
            if n%50==0 or x is None:
                print(n,notes[-1]['status'],flush=True)
    pd.DataFrame(records).to_csv(out/'sources.csv',index=False)
    assert sum(map(len,batch.values()))==len(jobs), 'incomplete exchange coverage'
    w11 = pd.read_csv(EARLIER,float_precision='round_trip')
    frames = []
    for venue,blocks in batch.items():
        x = np.vstack(blocks)
        x = x[(x[:,0]>=START)&(x[:,0]<STOP+DAY)]
        t,o,h,l,c,v,q = x.T
        assert np.array_equal(t,np.arange(START,STOP+DAY,STEP))
        assert np.isfinite(x).all() and (l>0).all() and (v>=0).all() and ((v>0)==(q>0)).all()
        assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
        traded = v>0
        avg = q[traded]/v[traded]
        assert (avg>=l[traded]-.01).all() and (avg<=h[traded]+.01).all()
        old = w11.loc[w11.venue==venue,FIELDS].head(288).to_numpy()
        np.testing.assert_allclose(x[-288:],old,rtol=1e-10,atol=1e-6)
        print(venue,len(x)-288,'zero volume',sum(v[:-288]==0))
        frames.append(pd.DataFrame(x[:-288,:6],columns=FIELDS[:6]).assign(venue=venue))
    pd.concat(frames).to_csv(out/'market.csv.gz',index=False,float_format='%.17g',
                             compression={'method':'gzip','mtime':0})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('cache',type=Path)
    args = parser.parse_args()
    run(args.out,args.cache)
