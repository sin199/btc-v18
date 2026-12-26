"""Reconstruct the identical query list using constituent fill times from daily/trades."""
import io
import json
from pathlib import Path
import sys
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

from market import BASE, MIN, fetch, sha
from anchor import DAY
from tape import daily_queries

PREFIX=BASE+'futures/um/daily/trades/BTCUSDT/'


def archive(name,root):
    url=PREFIX+name
    target=root/name
    check=target.with_suffix('.zip.CHECKSUM')
    digest,file=(check.read_text() if check.exists() else fetch(url+'.CHECKSUM').decode('ascii')).split()
    assert file.lstrip('*')==name
    raw=target.read_bytes() if target.exists() else fetch(url)
    assert sha(raw)==digest,name
    return raw,url,digest


def reduce_day(raw, day, wanted):
    on=np.zeros(1440,bool)
    on[(wanted-day*DAY)//MIN]=True
    n=gaps=0
    lo=hi=prev=None
    pieces=[]
    with ZipFile(io.BytesIO(raw)) as z:
        name='BTCUSDT-trades-'+str(pd.Timestamp(day*DAY,unit='ms').date())+'.csv'
        assert z.namelist()==[name]
        with z.open(name) as stream:
            iterator=pd.read_csv(stream,usecols=['id','time','price','qty','is_buyer_maker'],
                                 dtype={'is_buyer_maker':'bool'},chunksize=200000)
            for frame in iterator:
                ids=frame.id.to_numpy('int64')
                ts=frame.time.to_numpy('int64')
                if lo is None:
                    lo=int(ids[0])
                else:
                    assert ids[0]>hi and ts[0]>=prev
                    gaps+=int(ids[0]!=hi+1)
                delta=np.diff(ids)
                assert (delta>0).all() and (np.diff(ts)>=0).all()
                gaps+=int((delta!=1).sum())
                assert day*DAY<=ts[0]<=ts[-1]<(day+1)*DAY
                hi,prev=int(ids[-1]),int(ts[-1])
                n+=len(ids)
                use=on[(ts-day*DAY)//MIN]
                if not use.any():
                    continue
                arr=frame.loc[use,['price','qty']].to_numpy()
                fixed=np.rint(arr*[100,1e6]).astype('int64')
                assert (fixed>0).all() and np.max(np.abs(fixed/[100,1e6]-arr))<1.e-9
                sign=np.where(frame.is_buyer_maker.to_numpy()[use],-1,1)
                pieces.append(np.column_stack([ids[use],ts[use],fixed,sign]))
    return np.ascontiguousarray(np.concatenate(pieces),dtype='<i8'),dict(
        first_id=lo,last_id=hi,rows=n,day_id_gaps=gaps)


def job(cache,raw_dir,day,wanted):
    date=str(pd.Timestamp(day*DAY,unit='ms').date())
    name='BTCUSDT-trades-'+date+'.zip'
    path=cache/(date+'.npz')
    if path.exists():
        with np.load(path,allow_pickle=False) as obj:
            meta=json.loads(str(obj['meta']))
            assert np.array_equal(wanted,obj['times']) and meta['day']==date
            assert sha(obj['ticks'].tobytes())==meta['slice_sha256']
            return meta
    data,url,hashcode=archive(name,raw_dir)
    tape,stats=reduce_day(data,day,wanted)
    info=dict(day=date,url=url,sha256=hashcode,**stats,requested=len(wanted),saved=len(tape),
              slice_sha256=sha(tape.tobytes()))
    tmp=path.with_suffix('.partial')
    with tmp.open('wb') as f:
        np.savez_compressed(f,ticks=tape,times=wanted,meta=json.dumps(info,sort_keys=True))
    tmp.replace(path)
    return info


def run(cache,raw_dir,out,workers):
    cache.mkdir(exist_ok=True,parents=True)
    results=[]
    bad=[]
    jobs=daily_queries()
    with ThreadPoolExecutor(workers) as pool:
        q={pool.submit(job,cache,raw_dir,day,times):day for day,times in jobs.items()}
        for i,task in enumerate(as_completed(q),1):
            try:
                results.append(task.result())
            except Exception as e:
                date=str(pd.Timestamp(q[task]*DAY,unit='ms').date())
                bad.append(date)
                print(date,type(e).__name__,str(e)[:150],flush=True)
            if i%10==0 or i==len(jobs):
                print(i,'days',len(results),'verified',sum(z['rows'] for z in results),'rows',flush=True)
                if not results:
                    for t in q:
                        t.cancel()
                    raise ValueError('check archives')
    if bad:
        raise ValueError(bad)
    data=pd.DataFrame(results).sort_values('day')
    cols=['day','url','sha256','rows','first_id','last_id','day_id_gaps','requested','saved','slice_sha256']
    data[cols].to_csv(out,index=False,mode='x')
    print(data[['rows','saved','requested','day_id_gaps']].sum())


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:4]),int(sys.argv[4]))
