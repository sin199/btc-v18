"""Fetch only public USD-M archives. Save normalized, digest-checked caches outside Git."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import hashlib,io,sys,subprocess,zipfile
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
MONTHS=[str(x) for x in pd.period_range('2021-11','2026-11',freq='M')]
BASE='https://data.binance.vision/data/futures/um/monthly/'
SET={'bt5':('BTCUSDT','5m'),'et5':('ETHUSDT','5m'),'bt1':('BTCUSDT','1m'),'fees':('BTCUSDT','fundingRate')}


def url(tag,month):
    name,period=SET[tag]
    parent=f'klines/{name}/{period}' if tag!='fees' else f'fundingRate/{name}'
    return f'{BASE}{parent}/{name}-{period}-{month}.zip'


def sha(b):
    return hashlib.sha256(b).hexdigest()


def fetch(uri):
    return subprocess.check_output(['curl','-fsSL','--max-time','50','--retry','2',uri])


def path(cache,k,m):
    return cache/f'{k}-{m}.npz'


def verify_series(a,tag,month):
    lo=pd.Timestamp(month+'-01',tz='UTC')
    hi=lo+pd.offsets.MonthBegin()
    start,end=[v.value//1000000 for v in [lo,hi]]
    span=28800000 if tag=='fees' else 60000 if tag=='bt1' else 300000
    grid=np.arange(start,end,span)
    assert a.flags.c_contiguous and np.isfinite(a).all()
    if tag=='fees':
        assert np.array_equal(a[:,1],np.full(len(a),8))
        assert len(a)==len(grid) and abs(a[:,0]-grid).max()<=1000 and max(abs(a[:,2]))<1
        return
    assert np.array_equal(grid,a[:,0]),(month,len(a),len(grid))
    t,o,h,l,c,v,buy=a.T
    assert (l>0).all() and (l<=np.minimum(o,c)).all() and (np.maximum(o,c)<=h).all()
    assert ((v>=buy)&(buy>=0)).all()


def one(cache,tag,month):
    file=path(cache,tag,month)
    uri=url(tag,month)
    if file.exists():
        with np.load(file) as f:
            a=f['bars']
            code=str(f['sha'])
            assert str(f['url'])==uri and sha(a.tobytes())==str(f['normalized'])
    else:
        digest,filename=fetch(uri+'.CHECKSUM').decode().split()
        assert uri.endswith('/'+filename.lstrip('*'))
        data=fetch(uri)
        code=sha(data)
        assert code==digest
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            name=uri.rsplit('/',1)[1][:-4]+'.csv'
            assert z.namelist()==[name]
            raw=z.read(name)
        skip=int(not raw[:1].isdigit())
        df=pd.read_csv(io.BytesIO(raw),header=None,skiprows=skip,dtype='float64')
        if tag!='fees':
            assert (df[6]-df[0]==(60000 if tag=='bt1' else 300000)-1).all()
            df=df[[0,1,2,3,4,5,9]]
        a=np.ascontiguousarray(df.to_numpy(),dtype='<f8')
        verify_series(a,tag,month)
        with file.with_suffix('.tmp').open('wb') as out:
            np.savez_compressed(out,bars=a,sha=code,url=uri,normalized=sha(a.tobytes()))
        file.with_suffix('.tmp').replace(file)
    verify_series(a,tag,month)
    return dict(tag=tag,month=month,url=uri,sha256=code,rows=len(a),
                normalized=sha(a.tobytes()),zero=int((a[:,5]==0).sum()) if tag!='fees' else 0)


def series(cache,tag):
    index=pd.read_csv(ROOT/'sources.csv')
    f=index[index.tag==tag].set_index('month')
    arrays=[]
    for m in MONTHS:
        r=one(cache,tag,m)
        assert r==dict(month=m,**f.loc[m].to_dict())
        with np.load(path(cache,tag,m)) as z:
            arrays.append(z['bars'])
    return np.concatenate(arrays)


def main(cache,out):
    cache.mkdir(parents=True,exist_ok=True)
    records=[]
    bad=[]
    with ThreadPoolExecutor(6) as pool:
        jobs={pool.submit(one,cache,k,m):(k,m) for k in SET for m in MONTHS}
        for task in as_completed(jobs):
            try:
                records.append(task.result())
            except Exception as e:
                print(jobs[task],repr(e)[:135],flush=True)
                bad.append(jobs[task])
            if len(records)%30==0:
                print(len(records),'verified',flush=True)
    assert not bad,bad
    index=pd.DataFrame(records).sort_values(['tag','month'])
    index.to_csv(out,index=False,mode='x')
    print(index.groupby('tag')[['rows','zero']].sum())


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
