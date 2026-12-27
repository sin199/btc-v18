"""New daily receipts for RG13. No post-May 2026 day is eligible here."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
import csv
import sys
import os
import numpy as np
import pandas as pd

from near.archive import BASE,check,fingerprint,pinned
from near.price.inputs import ROOT,TEST,END
from near.predict import protect
from near.tape import schedule,folder,SPAN,SOURCE,read_source
from spot.prints.source import digest
from spot.prints.collect import ensure,read,FORMAT


def clock():
    protect('PRICE_LOCK')
    s=pd.read_csv(ROOT/'locked/selected.csv')
    t=s.t.to_numpy()
    check(np.all(np.diff(t)>0) and t[0]>=TEST and t[-1]+SPAN*1000<=END,'dates')
    return s


def pin(cache,output):
    plan=schedule(clock().t)
    cache.mkdir(parents=True,exist_ok=True)
    old={}
    for key in ('spot/prints/rollup.csv','spot/transfer/rollup.csv'):
        with pinned(key).open() as f:
            for row in csv.DictReader(f):
                d=row['date']
                if d in plan and row['kind']=='perp':
                    check(old.setdefault(d,row['zip_sha256'])==row['zip_sha256'],'parent hash')
    with ThreadPoolExecutor(5) as pool:
        rows=list(pool.map(lambda d:digest(cache,('perp',d)),plan))
    check(all(r[2]=='ok' and r[4]==old.get(r[1],r[4]) for r in rows),'missing or revised day')
    with output.open('x',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(SOURCE)
        w.writerows(rows)
    print(len(plan),'days',len(old),'verified against parent,',len(plan)-len(old),'new')


def fetch(decoder,cache,out):
    protect('EXTENSION_DATES')
    check(fingerprint(BASE/'spot/prints/decode.cpp')==
          '93a0cc2ad49d2e663e7dcd555fd7cf6ca8444f90598885e0504c980d4bbfc832','decoder')
    plan=schedule(clock().t)
    items=read_source(ROOT/'trades.csv',plan)
    cache=folder(cache,plan)
    cache.mkdir(parents=True,exist_ok=True)
    results={}
    failures={}
    threads=int(os.getenv('NEAR_JOBS','3'))
    check(1<=threads<=4,'jobs')
    with ThreadPoolExecutor(threads) as pool:
        jobs={pool.submit(ensure,decoder,cache,r,plan[r[1]]):r[1] for r in items}
        for n,future in enumerate(as_completed(jobs),1):
            try:
                results[jobs[future]]=future.result()
            except Exception as e:
                failures[jobs[future]]=str(e)[:160]
                print(jobs[future],failures[jobs[future]],flush=True)
            if n%25==0 or n==len(items):
                print(n,'/',len(plan),'received',sum(v['total_records'] for v in results.values()),
                      'errors',len(failures),flush=True)
            if len(failures)>3:
                for task in jobs:
                    task.cancel()
                break
    check(not failures,failures)
    with out.open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=FORMAT,lineterminator='\n')
        w.writeheader()
        w.writerows(results[d] for d in plan)


def paths(cache,report):
    protect('EXTENSION_DATES')
    f=clock()
    plan=schedule(f.t)
    dates=read_source(ROOT/'trades.csv',plan)
    records=pd.read_csv(report).set_index('date')
    check(records.index.tolist()==list(plan),'daily logs')
    parts=folder(cache,plan)
    values=[]
    stamps=[]
    for row in dates:
        day=row[1]
        r=records.loc[day]
        check(r.zip_sha256==row[4],day)
        sec=np.concatenate([np.arange(a,b) for _,a,b,_ in plan[day]])
        sec+=int(pd.Timestamp(day,tz='UTC').timestamp())
        v=read(parts,'perp-'+day,r)
        check(len(v)==len(sec) and v[:,7].sum()==r.selected_records,day)
        check(np.all((v[:,0]==0)|(v[:,0]//1000==sec)),day)
        stamps.append(sec)
        values.append(v)
    s=np.concatenate(stamps)
    x=np.concatenate(values)
    j=np.searchsorted(s,f.t.to_numpy()//1000)
    check((np.diff(s)>0).all() and np.array_equal(s[j]*1000,f.t) and
          (s[j+SPAN-1]-s[j]==SPAN-1).all(),'alignment')
    return f,np.stack([x[i:i+SPAN] for i in j])


if __name__=='__main__':
    {'pin':pin,'fetch':fetch}[sys.argv[1]](*map(Path,sys.argv[2:]))
