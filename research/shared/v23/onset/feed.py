"""Verified one-minute public OHLC, packed in 0.0001 units of USDT against each 5m close."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
PREV=HERE.parent/'balance'
sys.path.insert(0,str(PREV))
from balance import D, H, STEP, END, SIDES, WINDOWS, guard, check, np, pd
from cadence import data
from history import cached, hashof
from model import inputs

SCALE=10000
MINUTE=60_000
START=1702771200000
STOP=START+3*END*STEP
OK='https://www.okx.com/api/v5/public/market-data-history?module=2&instType=SWAP&instFamilyList=BTC-USDT'
BN='https://data.binance.vision/data/futures/um/'
PAIR='BTC-USDT-SWAP'


def verify(name):
    subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=HERE,check=True)


def pinned():
    verify('INPUTS')
    guard()
    check('CALLS')


def bars(k):
    x=pd.concat([data(y,k) for y in (2024,2025,2026)],ignore_index=True)
    np.testing.assert_array_equal(x.t,np.arange(START+STEP,STOP+STEP,STEP))
    return x


def sources(cache):
    result=[]
    for mode,dates,width,fmt in [
        ('monthly',pd.date_range('2023-12-01','2026-11-01',freq='MS'),9,'%Y-%m'),
        ('daily',pd.date_range('2026-12-01','2026-12-16',freq='D'),8,'%Y-%m-%d')]:
        for j in range(0,len(dates),width):
            chunk=dates[j:j+width]
            query=OK+f'&dateAggrType={mode}&begin={chunk[0].value//10**6}&end={chunk[-1].value//10**6+3600000}'
            doc=json.loads(cached(cache,query))
            assert doc['code']=='0'
            links={r['filename']:r['url'] for row in doc['data'][0]['details'] for r in row['groupDetails']}
            for day in chunk:
                dt=day.strftime(fmt)
                if day<pd.Timestamp('2026-12-16'):
                    result.append(('bn',dt,BN+f'{mode}/klines/BTCUSDT/1m/BTCUSDT-1m-{dt}.zip'))
                name=f'{PAIR}-candlesticks-{dt}.zip'
                url=links[name]
                assert url.startswith('https://static.okx.com/cdn/okex/traderecords/candlesticks/') and url.split('?')[0].endswith('/'+name)
                result.append(('okx',dt,url))
    return result


def parse(cache,job):
    k,dt,url=job
    raw=cached(cache,url)
    digest=hashof(raw)
    name=url.split('?')[0].split('/')[-1]
    official=''
    if k=='bn':
        official=cached(cache,url+'.CHECKSUM').decode().split()
        assert official==[digest,name],dt
        official=digest
    with ZipFile(io.BytesIO(raw)) as z:
        with z.open(name[:-4]+'.csv') as f:
            frame=pd.read_csv(f)
    n_raw=len(frame)
    # Identical rows occur twice in some OKX monthly files. Reject conflicting duplicates.
    frame=frame.drop_duplicates()
    if k=='bn':
        t=frame.iloc[:,0].to_numpy(dtype='int64')
        assert (frame.iloc[:,6].to_numpy()==t+MINUTE-1).all(),dt
    else:
        assert frame.instrument_name.eq(PAIR).all() and frame.confirm.eq(1).all(),dt
        t=frame.open_time.to_numpy(dtype='int64')
    x=frame.iloc[:,1:5].to_numpy(dtype=float)
    v=frame.iloc[:,5].to_numpy(dtype=float)
    assert np.isfinite(x).all() and (x>0).all() and np.isfinite(v).all() and (v>=0).all()
    assert (x[:,1]==x.max(axis=1)).all() and (x[:,2]==x.min(axis=1)).all()
    assert not (t%MINUTE).any() and len(np.unique(t))==len(t)
    np.testing.assert_allclose(SCALE*x,np.rint(SCALE*x),rtol=0,atol=1e-5)
    assert x.max()*SCALE < 2**31
    part=(t>=START)&(t<STOP)
    info=dict(venue=k,period=dt,url=url,sha256=digest,official=official,rows=len(t),exact_duplicates=n_raw-len(t),
              used=part.sum(),first=t.min(),last=t.max(),zero=(part&(v==0)).sum())
    return info,t[part],np.rint(SCALE*x[part]).astype('int32'),v[part]==0


def validate(x,b):
    assert x.shape==(len(b)*5,4)
    block=x.reshape(-1,5,4)
    reconstructed=np.column_stack((block[:,0,0],block[:,:,1].max(1),block[:,:,2].min(1),block[:,-1,3]))
    expected=b[['open','high','low','close']].to_numpy()*SCALE
    bad=np.flatnonzero((np.abs(reconstructed-expected)>1.e-6).any(1))
    return bad


def anomalies(k,b,x,zero,cache):
    bad=validate(x,b)
    gaps=np.flatnonzero(zero.reshape(-1,5).any(1))
    suspect=np.union1d(bad,gaps)
    rows,trace=[],[]
    if len(suspect):
        assert k=='bn'
        for day in np.unique(suspect//D):
            start=START+int(day)*D*STEP
            dt=str(pd.Timestamp(start,unit='ms').date())
            for interval,n,size in [('1m',1440,MINUTE),('5m',288,STEP)]:
                name=f'BTCUSDT-{interval}-{dt}.zip'
                url=BN+f'daily/klines/BTCUSDT/{interval}/'+name
                raw=cached(cache,url)
                digest=hashof(raw)
                assert cached(cache,url+'.CHECKSUM').decode().split()==[digest,name]
                with ZipFile(io.BytesIO(raw)) as z:
                    df=pd.read_csv(z.open(name[:-4]+'.csv'))
                np.testing.assert_array_equal(df.iloc[:,0],start+np.arange(n)*size)
                actual=df.iloc[:,1:5].values*SCALE
                source=x if interval=='1m' else b[['open','high','low','close']].values*SCALE
                disagree=np.any(abs(source[day*n:(day+1)*n]-actual)>1e-5,axis=1)
                trace.append(dict(url=url,sha256=digest,official=digest,disagreements=int(disagree.sum())))
        for i in suspect:
            rows.append(dict(venue=k,idx=i,t=int(b.t.iat[i]),mismatch=i in bad,
                             zero_minutes=int(zero[i*5:i*5+5].sum())))
    return rows,trace


def usable(k,b):
    q=pd.read_csv(HERE/'prices/exclusions.csv')
    ok=b.volume.gt(0).to_numpy()
    ok[q.loc[q.venue==k,'idx'].to_numpy(dtype=int)]=False
    return np.lib.stride_tricks.sliding_window_view(ok,H+1).all(axis=1)


def minute(k,b):
    with gzip.open(HERE/'prices'/f'{k}.i32.gz','rb') as f:
        delta=np.frombuffer(f.read(),dtype='<i4').reshape(-1,5,4)
    x=(delta+np.rint(b.close.values*SCALE).astype('int32')[:,None,None]).reshape(-1,4)
    q=pd.read_csv(HERE/'prices/exclusions.csv')
    np.testing.assert_array_equal(validate(x,b),q.loc[(q.venue==k)&q.mismatch,'idx'].values)
    return x


def run(out,cache):
    pinned()
    cache.mkdir(parents=True,exist_ok=True)
    jobs=sources(cache)
    print('archives',len(jobs),flush=True)
    x={k:np.zeros((3*END*5,4),dtype='int32') for k in ['bn','okx']}
    log=[]
    zeros={k:np.zeros(len(z),bool) for k,z in x.items()}
    skip,trace=[],[]
    with ThreadPoolExecutor(4) as pool:
        for i,(item,t,values,zero) in enumerate(pool.map(lambda j:parse(cache,j),jobs)):
            log.append(item)
            dest=x[item['venue']]
            ix=(t-START)//MINUTE
            assert not dest[ix].any()
            dest[ix]=values
            zeros[item["venue"]][ix]=zero
            if i%12==0: print(i,item['period'],flush=True)
    for k,prices in x.items():
        missing=np.flatnonzero(prices[:,0]==0)
        print(k,len(missing),'missing',list(START+missing[:5]*MINUTE),flush=True)
        assert not len(missing)
        omitted,checked=anomalies(k,bars(k),prices,zeros[k],cache)
        skip.extend(omitted)
        trace.extend(checked)
    out.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(skip).to_csv(out/'exclusions.csv',index=False)
    pd.DataFrame(trace).to_csv(out/'daily.csv',index=False)
    pd.DataFrame(log).to_csv(out/'sources.csv',index=False)
    for k,prices in x.items():
        delta=prices.reshape(-1,5,4)-np.rint(bars(k).close.values*SCALE).astype('int32')[:,None,None]
        (out/f'{k}.i32.gz').write_bytes(gzip.compress(delta.astype('<i4').tobytes(),compresslevel=6,mtime=0))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('cache',type=Path)
    a=p.parse_args()
    run(a.out,a.cache)
