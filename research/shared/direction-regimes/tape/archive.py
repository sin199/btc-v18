"""Decode both ways, compare and cache only the requested UTC seconds. Default cache is bounded."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import csv
import json
import os
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

from tape.source import DAY, PREFIX, WIDTH, segments, calls, get_hash, filename, fetch
from tape.independent import group

HEADER = 'agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker'
FIELDS = ['day','status','sha256','bytes','rows','id_gaps','time_disorder','windows',
          'seconds','prints','matched','seconds_sha256']
COLS = 8


def primary(blob,start,slices):
    head = blob[:blob.index(b'\n')].strip().decode().lower()
    skip = int(not head[0].isdigit())
    assert not skip or head.startswith(HEADER), head
    table = pd.read_csv(BytesIO(blob),header=None,skiprows=skip,usecols=[0,1,2,5,6],
                       dtype={0:'int64',1:'float64',2:'float64',5:'int64',6:bool})
    t=table[5].values
    ids=table[0].values
    assert len(ids) and t.min()>=start and t.max()<start+DAY*1000
    assert (np.diff(ids)>0).all()
    gaps=np.flatnonzero(np.diff(ids)!=1)
    disorder=int(np.sum(t[1:]<t[:-1]))
    if disorder:
        table=table.iloc[np.argsort(t,kind='stable')].reset_index(drop=True)
        t=table[5].values
    sections=[]
    for a,b,j,offset in slices:
        l,r=np.searchsorted(t,[start+a*1000,start+b*1000])
        targets=table.iloc[l:r]
        time=targets[5].to_numpy()
        one=np.zeros((b-a,COLS),dtype='<i8')
        if len(time):
            p=targets[1].values*100
            q=targets[2].values*1000
            price=np.rint(p).astype('int64')
            qty=np.rint(q).astype('int64')
            assert (price>0).all() and (qty>0).all()
            assert np.max(abs(price-p))<1.e-5 and np.max(abs(qty-q))<1.e-5
            buy=~targets[6].values
            second=(time-start)//1000-a
            assert second.min()>=0 and second.max()<b-a
            first=np.r_[0,np.flatnonzero(np.diff(second))+1]
            limit=np.r_[first[1:],len(time)]
            one[second[first]]=np.column_stack([
                time[first],price[first],np.maximum.reduceat(price,first),np.minimum.reduceat(price,first),
                price[limit-1],np.add.reduceat(qty*buy,first),np.add.reduceat(qty*~buy,first),limit-first])
        sections.append(one)
    return np.vstack(sections),len(ids),len(gaps),disorder


def decode(path,rec,sections):
    day,status,url,expected=rec
    size=sum(b-a for a,b,_,_ in sections)
    file=filename(day)
    assert url==PREFIX+file
    base=datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    start=int(base.timestamp()*1000)
    if status=='ok':
        assert get_hash(path,day)==tuple(rec)
        source=path/file
        raw=source.read_bytes() if source.exists() else fetch(url)
        if raw is None:
            status='no_zip'
    if status=='ok':
        assert sha256(raw).hexdigest()==expected
        with ZipFile(BytesIO(raw)) as z:
            member=file[:-4]+'.csv'
            assert z.namelist()==[member]
            blob=z.read(member)
        result,n,gaps,disorder=primary(blob,start,sections)
        check=group(blob,start,sections,sorted_time=(disorder==0))
        np.testing.assert_array_equal(result,check)
        stats=[len(raw),n,gaps,disorder,len(sections),size,int(check[:,7].sum()),size]
    else:
        assert status in ['no_checksum','no_zip']
        result=np.full((size,COLS),-1,dtype='<i8')
        stats=[0,0,0,0,len(sections),size,0,0]
    row=[day,status,expected,*stats,sha256(result.tobytes()).hexdigest()]
    assert len(row)==len(FIELDS)
    return dict(zip(FIELDS,row)),result


def ensure(path,record,sections):
    day=record[0]
    target=path/(day+'.npy')
    meta=path/(day+'.json')
    if target.exists() and meta.exists():
        info=json.loads(meta.read_text())
        data=np.load(target,allow_pickle=False)
        assert info['day']==day and info['sha256']==record[-1]
        assert info['segments']==[list(x) for x in sections]
        assert info['seconds_sha256']==sha256(data.tobytes()).hexdigest()
        return {k:info[k] for k in FIELDS}
    info,data=decode(path,record,sections)
    with target.with_suffix('.part').open('wb') as f:
        np.save(f,data,allow_pickle=False)
    target.with_suffix('.part').replace(target)
    meta.write_text(json.dumps(dict(info,segments=sections),sort_keys=True))
    return info


def run(folder,index,target):
    folder.mkdir(parents=True,exist_ok=True)
    sectors=segments(calls().t)
    with index.open() as f:
        rows=list(csv.reader(f))[1:]
    assert [r[0] for r in rows]==sorted(sectors)
    entries={}
    failures=[]
    workers=int(os.environ.get('RG_JOBS',3))
    assert 1<=workers<=4
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs={pool.submit(ensure,folder,r,sectors[r[0]]):r[0] for r in rows}
        for n,j in enumerate(as_completed(jobs),1):
            day=jobs[j]
            try:
                entries[day]=j.result()
            except Exception as exc:
                import traceback
                if len(failures)<4:
                    traceback.print_exc()
                print(day,'failed:',type(exc).__name__,str(exc)[:140],flush=True)
                failures.append(day)
            if n%20==0 or n==len(rows) or n==1:
                print(n,'of',len(rows),'checked. failures',len(failures),
                      'total bytes',sum(r['bytes'] for r in entries.values()),flush=True)
    if failures:
        raise RuntimeError(failures[:8])
    y=pd.DataFrame([entries[day] for day in sorted(entries)],columns=FIELDS)
    assert y.seconds.sum()==WIDTH*980
    y.to_csv(target,mode='x',index=False)
    print(y.sum(numeric_only=True).to_dict())
    print(y.status.value_counts().to_dict())


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
