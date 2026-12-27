"""Lock and stream the union of all clocks, reading each UTC daily archive once."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import csv
import os
import json
import sys
import numpy as np
import pandas as pd

from near.archive import HERE,BASE,check,pinned,fingerprint
from near.predict import protect
from near.inputs import END,TEST
from spot.prints.source import digest, link
from spot.prints.collect import ensure,read,FORMAT

SPAN=37*60
SOURCE=['kind','date','status','url','sha256']


def load_clock():
    protect('PREDICTIONS')
    c=pd.read_csv(HERE/'locked/core.csv.gz')
    n=pd.read_csv(HERE/'locked/selected.csv')
    rows=pd.concat([c[['t','prior_close']],n[['t','prior_close']]],ignore_index=True)
    rows=rows.sort_values('t').reset_index(drop=True)
    check(rows.t.is_unique and (rows.t>=TEST).all() and (rows.t+SPAN*1000<=END).all(),'cohort')
    return rows


def schedule(times):
    plan=defaultdict(list)
    for t in sorted(times):
        check(t%60000==0,'non-minute anchor')
        a=t//1000
        b=a+SPAN
        while a<b:
            first=a%86400
            day=datetime.fromtimestamp(a,timezone.utc).date().isoformat()
            last=min(first+(b-a),86400)
            if plan[day] and plan[day][-1][2]>=first:
                prev=plan[day][-1]
                plan[day][-1]=(0,prev[1],max(prev[2],last),0)
            else:
                plan[day].append((0,first,last,0))
            a+=last-first
    return dict(sorted(plan.items()))


def stamp(cache,target):
    cache.mkdir(parents=True,exist_ok=True)
    plan=schedule(load_clock().t)
    old={}
    for file in ('spot/prints/rollup.csv','spot/transfer/rollup.csv'):
        for r in csv.DictReader(pinned(file).read_text().splitlines()):
            if r['kind']=='perp' and r['date'] in plan:
                check(old.setdefault(r['date'],r['zip_sha256'])==r['zip_sha256'],r['date'])
    with ThreadPoolExecutor(4) as pool:
        rows=list(pool.map(lambda day:digest(cache,('perp',day)),plan))
    check(all(r[2]=='ok' and old.get(r[1],r[4])==r[4] for r in rows),'trade revision or absence')
    with target.open('x',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(SOURCE)
        w.writerows(rows)
    print('days',len(rows),'prior days',len(old),'additional',len(rows)-len(old))


def read_source(index,plan):
    with index.open() as f:
        source=list(csv.reader(f))
    check(source.pop(0)==SOURCE,'manifest header')
    check([r[1] for r in source]==list(plan), 'daily sequence')
    for kind,day,status,url,h in source:
        check(kind=='perp' and status=='ok' and url==link(kind,day) and len(h)==64,day)
    return source


def folder(cache,plan):
    # Prevent reuse of another experiment's per-date windows.
    key=sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()
    return cache/key


def collect(program,cache,index,target):
    check(fingerprint(BASE/'spot/prints/decode.cpp')==
          '93a0cc2ad49d2e663e7dcd555fd7cf6ca8444f90598885e0504c980d4bbfc832','decoder')
    plan=schedule(load_clock().t)
    source=read_source(index,plan)
    destination=folder(cache,plan)
    destination.mkdir(exist_ok=True,parents=True)
    threads=int(os.getenv('NEAR_JOBS','3'))
    check(1<=threads<=5,'workers')
    log={}
    failures=[]
    with ThreadPoolExecutor(threads) as pool:
        jobs={pool.submit(ensure,program,destination,row,plan[row[1]]):row[1] for row in source}
        for j,job in enumerate(as_completed(jobs),1):
            day=jobs[job]
            try:
                log[day]=job.result()
            except Exception as exc:
                failures.append((day,str(exc)[:120]))
                print(failures[-1],flush=True)
            if j%20==0 or j==len(source):
                print(j,'of',len(source),'errors',len(failures),'trades',sum(r['total_records'] for r in log.values()),flush=True)
            if len(failures)>=4:
                for other in jobs:
                    other.cancel()
                break
    check(not failures,failures)
    with target.open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=FORMAT,lineterminator='\n')
        w.writeheader()
        w.writerows(log[k] for k in plan)


def data(cache,source,report):
    clock=load_clock()
    plan=schedule(clock.t)
    origin=read_source(source,plan)
    valid=pd.read_csv(report).set_index('date')
    check(valid.index.tolist()==list(plan),'coverage')
    chunks=[]
    seconds=[]
    for row in origin:
        date=row[1]
        record=valid.loc[date]
        check(record.kind=='perp' and record.zip_sha256==row[4],date)
        a=read(folder(cache,plan),'perp-'+date,record)
        times=np.concatenate([np.arange(u,v) for _,u,v,_ in plan[date]])+int(pd.Timestamp(date,tz='UTC').timestamp())
        check(len(a)==len(times) and a[:,7].sum()==record.selected_records,date)
        for j in (0,9,11):
            check(((a[:,j]==0)|(a[:,j]//1000==times)).all(),date)
        seconds.append(times)
        chunks.append(a)
    stream=np.concatenate(chunks)
    at=np.concatenate(seconds)
    idx=np.searchsorted(at,clock.t.to_numpy()//1000)
    check((np.diff(at)>0).all() and (at[idx]==clock.t.to_numpy()//1000).all(),'order')
    check((at[idx+SPAN-1]-at[idx]==SPAN-1).all(),'incomplete window')
    return clock,np.stack([stream[i:i+SPAN] for i in idx])


if __name__=='__main__':
    {'stamp':stamp,'collect':collect}[sys.argv[1]](*map(Path,sys.argv[2:]))
