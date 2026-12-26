"""Recover one continuous 37-minute window per pre-existing quarter-hour G alarm."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from hashlib import sha256
import os
from pathlib import Path
import sys
import pandas as pd
import numpy as np

from spot.source import HERE, ROOT, TEST, END, STEP, DAY, require
from spot.prints.source import digest, link
from spot.prints.collect import ensure, read, FORMAT

FOLDER = HERE/'transfer'
CLOCK = '2e0a2e9c9d74248c5a00ceeee5140247140ce5062535d42364bbd92d23ca2b8c'
LENGTH = 37*60


def clocks():
    src = ROOT/'phase/locked/calls15.csv.gz'
    require(sha256(src.read_bytes()).hexdigest() == CLOCK, 'different clock')
    x = pd.read_csv(src, usecols=['t','G','s15','G_act'])
    x = x[(x.t >= TEST) & (x.t < END) & (x.G_act == 1)].reset_index(drop=True)
    require(len(x)==631 and x.G.ne(0).all() and (np.diff(x.t) >= 60*STEP).all(), 'selector')
    require((x.t % (30*STEP) == 15*STEP).all() and x.t.iloc[-1]+LENGTH*1000 < END, 'phase')
    return x[['t','G','s15']]


def slots():
    out = defaultdict(list)
    for t in clocks().t:
        done = 0
        while done < LENGTH:
            start = t + done*1000
            date = pd.Timestamp(start, unit='ms', tz='UTC').date().isoformat()
            u = start%DAY//1000
            k = min(LENGTH-done,86400-u)
            out[date].append((t,u,u+k,done))
            done += k
    require(sum(v-u for group in out.values() for _,u,v,_ in group)==631*LENGTH, 'loss')
    return dict(sorted(out.items()))


def index(cache, file):
    cache.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda day: digest(cache,('perp',day)),slots()))
    prior = {r.url:r.sha256 for r in pd.read_csv(HERE/'prints/archives.csv').itertuples()}
    overlap = sum(r[3] in prior for r in rows)
    for kind,day,status,url,h in rows:
        require(kind=='perp' and status=='ok' and url==link(kind,day), (day,status))
        require(h and prior.get(url,h)==h, ('version',day))
    with file.open('x',newline='') as f:
        w = csv.writer(f,lineterminator='\n')
        w.writerow(['kind','date','status','url','sha256'])
        w.writerows(rows)
    print('official hashes',len(rows),'previous UTC days',overlap,'additional',len(rows)-overlap)


def gather(exe,cache,source,out):
    cache.mkdir(exist_ok=True, parents=True)
    with source.open() as f:
        rows = list(csv.reader(f))[1:]
    plan = slots()
    require([r[1] for r in rows] == list(plan), 'wrong dates')
    n = int(os.environ.get('PRINT_JOBS','2'))
    require(1<=n<=4, 'bad number of workers')
    collected, errors = {}, []
    with ThreadPoolExecutor(max_workers=n) as pool:
        work = {pool.submit(ensure,exe,cache,row,plan[row[1]]):row[1] for row in rows}
        for j, job in enumerate(as_completed(work),1):
            try:
                collected[work[job]] = job.result()
            except Exception as e:
                errors.append((work[job],repr(e)[:200]))
                print(errors[-1],flush=True)
            if j%25==0 or j==len(rows):
                print(j,len(errors),'failures',sum(r['bytes'] for r in collected.values()),'bytes',flush=True)
            if len(errors) >= 4:
                for task in work:
                    task.cancel()
                break
    require(not errors, errors)
    with out.open('x',newline='') as f:
        w = csv.DictWriter(f,fieldnames=FORMAT,lineterminator='\n')
        w.writeheader()
        w.writerows(collected[d] for d in plan)


def load(cache, manifest, width):
    """Only the first 120s are exposed by the prediction entry point."""
    require(width in (120,LENGTH),width)
    rec = pd.read_csv(manifest).set_index('date')
    pins = pd.read_csv(FOLDER/'sources.csv').set_index('date')
    plan = slots()
    require(list(rec.index)==list(pins.index)==list(plan),'days')
    result = {}
    for day,grid in plan.items():
        meta = rec.loc[day]
        require(meta.kind=='perp' and meta.zip_sha256==pins.at[day,'sha256'],day)
        a = read(cache,'perp-'+day,meta)
        idx = 0
        for t,u,v,start in grid:
            use = min(width-start,v-u)
            if use>0:
                if t not in result:
                    result[t] = np.full((width,14),-1,dtype='<i8')
                result[t][start:start+use] = a[idx:idx+use]
            idx += v-u
        require(idx==len(a),day)
    require(sorted(result)==list(clocks().t),'mismatched windows')
    x = np.stack([result[t] for t in sorted(result)])
    require((x>=0).all(),'missing time')
    return x


if __name__=='__main__':
    {'index': index, 'gather': gather}[sys.argv[1]](*map(Path,sys.argv[2:]))
