"""Decode each verified ZIP in two independent ways. Keep only scheduled seconds."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import json
import sys
import numpy as np
import pandas as pd

from .calendar import records, clocks
from .files import check, utc, csv, require_files, jobs, PARENT, HERE
from near.archive import fetch, fingerprint
from near.readback import decode as decimal_decode
from spot.prints.collect import run_decoder


def program_ok():
    check(fingerprint(PARENT/'spot/prints/decode.cpp')==
          '93a0cc2ad49d2e663e7dcd555fd7cf6ca8444f90598885e0504c980d4bbfc832','decoder revision')


def key(item):
    return sha256(json.dumps(item,separators=(',',':')).encode()).hexdigest()


def seconds(slots):
    return np.concatenate([np.arange(a,b) for _,a,b,_ in slots])


def read(cache,item):
    day,u,zid,slots=item
    with np.load(cache/(day+'.npz'),allow_pickle=False) as z:
        x=z['x']
        info=json.loads(str(z['info']))
    verify(info,x,item)
    return x,info


def verify(info,x,item):
    day,_,zid,slots=item
    check(info['date']==day and info['sha256']==zid and info['schedule']==key(item),day)
    s=seconds(slots)
    n=len(s)
    check(x.shape==(n,14) and x.dtype==np.dtype('<i8') and n==info['seconds'],'seconds '+day)
    check(np.all((x[:,0]==0)|((x[:,0]-utc(day))//1000==s)),'UTC alignment '+day)
    check(info['selected']==x[:,7].sum() and info['backwards']==0,'chronology '+day)
    check(sha256(x.tobytes()).hexdigest()==info['seconds_sha']==info['decimal_sha'],'decode '+day)


def collect(program,cache,item):
    day,url,zid,slots=item
    path=cache/(day+'.npz')
    if path.exists():
        return read(cache,item)[1]
    blob=fetch(url)
    check(sha256(blob).hexdigest()==zid,'ZIP digest '+day)
    expected=url.split('/')[-1][:-4]+'.csv'
    with ZipFile(BytesIO(blob)) as archive:
        check(archive.namelist()==[expected],'trade archive '+day)
        with archive.open(expected) as member:
            x,counts=run_decoder(member,program,'perp',day,slots)
        with archive.open(expected) as member:
            test=decimal_decode(member,seconds(slots).tolist(),utc(day))
    rows,selected,jumps,local,reverse=counts
    dig=sha256(x.tobytes()).hexdigest()
    check(test==(rows,selected,jumps,reverse,len(x),dig),('independent decoder disagreement',day))
    info=dict(date=day,sha256=zid,bytes=len(blob),schedule=key(item),records=rows,selected=selected,
              jumps=jumps,jumps_overlapping=local,backwards=reverse,seconds=len(x),
              seconds_sha=dig,decimal_sha=test[-1])
    verify(info,x,item)
    temp=path.with_suffix('.part')
    with temp.open('wb') as f:
        np.savez_compressed(f,x=x,info=json.dumps(info,sort_keys=True))
    temp.replace(path)
    return info


def run(program,cache,target):
    require_files('TAPE')
    program_ok()
    cache.mkdir(parents=True,exist_ok=True)
    dates=list(records())
    results={}
    failures={}
    with ProcessPoolExecutor(jobs()) as pool:
        todo={pool.submit(collect,program,cache,item):item[0] for item in dates}
        for i,future in enumerate(as_completed(todo),1):
            day=todo[future]
            try:
                results[day]=future.result()
            except Exception as exc:
                failures[day]=str(exc)[:200]
                print(day,failures[day],flush=True)
                if len(failures)>6:
                    for task in todo:
                        task.cancel()
                    break
            if i%20==0 or i==len(dates):
                print(i,'/',len(dates),sum(v['records'] for v in results.values()),
                      'trades, errors',len(failures),flush=True)
    check(not failures,failures)
    csv(pd.DataFrame([results[i[0]] for i in dates]),target)


def windows(cache):
    f,_=clocks()
    table=[]
    x=np.empty((len(f),37*60,14),dtype='<i8')
    filled=np.zeros((len(f),37*60),bool)
    times=f.t.to_numpy()//1000
    for item in records():
        part,info=read(cache,item)
        table.append(info)
        s=seconds(item[3])+utc(item[0])//1000
        for i in np.flatnonzero((times<=s[-1])&(times+37*60>s[0])):
            a,b=np.searchsorted(s,[times[i],times[i]+37*60])
            ix=s[a:b]-times[i]
            check(not filled[i,ix].any(),'duplicate seconds')
            x[i,ix]=part[a:b]
            filled[i,ix]=True
    check(filled.all(),'missing second in a requested path')
    if (HERE/'tape.csv').exists():
        pd.testing.assert_frame_equal(pd.DataFrame(table),pd.read_csv(HERE/'tape.csv'))
    return f,x


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
