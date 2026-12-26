"""Stream official Binance BTCUSDT aggregate-trade days and retain requested minutes only."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import io
import json
from pathlib import Path
from zipfile import ZipFile
import numpy as np
import pandas as pd
from anchor import DAY, requests
from market import BASE, MIN, ROOT, fetch, sha

ADDR = BASE+'futures/um/daily/aggTrades/BTCUSDT/'


def daily_queries():
    grid = pd.read_csv(ROOT/'anchor/target.csv')
    table = requests(grid)
    needs = {int(day):np.unique(p.minute.to_numpy()) for day,p in table.groupby(table.minute//DAY)}
    count = pd.read_csv(ROOT/'anchor/days.csv')
    assert count.set_index('day').minutes.to_dict() == {dt:len(x) for dt,x in needs.items()}
    return needs


def archive(day, folders):
    name = 'BTCUSDT-aggTrades-'+day+'.zip'
    url = ADDR+name
    ref = fetch(url+'.CHECKSUM').decode('ascii').split()
    assert ref[1].lstrip('*') == name
    for folder in folders:
        spot = folder/name
        if spot.is_file():
            data = spot.read_bytes()
            if sha(data)==ref[0]:
                return url,ref[0],data
    data = fetch(url)
    assert sha(data)==ref[0],name
    return url,ref[0],data


def parse(blob, day, wanted):
    subset = np.zeros(1440,dtype=bool)
    subset[(wanted-day*DAY)//MIN] = True
    collected = []
    total, gaps = 0, 0
    start_id = end_id = old_stamp = None
    with ZipFile(io.BytesIO(blob)) as f:
        assert f.namelist()==['BTCUSDT-aggTrades-'+str(pd.Timestamp(day*DAY,unit='ms').date())+'.csv']
        with f.open(f.namelist()[0]) as stream:
            reader = pd.read_csv(stream,usecols=['agg_trade_id','transact_time','price','quantity','is_buyer_maker'],
                                 chunksize=180000,dtype={'is_buyer_maker':'bool'})
            for z in reader:
                ids = z.agg_trade_id.to_numpy('int64')
                ts = z.transact_time.to_numpy('int64')
                total += len(z)
                if start_id is None:
                    start_id = int(ids[0])
                else:
                    assert ids[0] > end_id and ts[0] >= old_stamp
                    gaps += int(ids[0] != end_id+1)
                assert np.all(np.diff(ts)>=0) and np.all(np.diff(ids)>0)
                assert ts[0]>=day*DAY and ts[-1]<(day+1)*DAY
                gaps += int((np.diff(ids)!=1).sum())
                old_stamp, end_id = int(ts[-1]),int(ids[-1])
                use = subset[(ts-day*DAY)//MIN]
                if not use.any():
                    continue
                vals = z.loc[use,['price','quantity']].to_numpy()
                fixed = np.rint(vals * [100,1000000]).astype(np.int64)
                assert (fixed>0).all() and np.max(np.abs(vals-fixed/[100,1000000])) < 1.e-9
                sign = np.where(z.is_buyer_maker.to_numpy()[use],-1,1)
                collected.append(np.column_stack([ids[use],ts[use],fixed,sign]))
    a = np.ascontiguousarray(np.concatenate(collected),dtype='<i8')
    return a,dict(rows=total,first_id=start_id,last_id=end_id,day_id_gaps=gaps)


def collect(cache, folders, key, times):
    name = str(pd.Timestamp(key*DAY,unit='ms').date())
    output = cache/(name+'.npz')
    if output.exists():
        with np.load(output, allow_pickle=False) as obj:
            meta = json.loads(str(obj['meta']))
            assert meta['day']==name and np.array_equal(obj['times'],times)
            assert sha(obj['ticks'].tobytes()) == meta['slice_sha256']
            return meta
    url,digest,data = archive(name,folders)
    ticks, info = parse(data,key,times)
    meta = dict(day=name, url=url, sha256=digest, **info,requested=len(times),saved=len(ticks),
                slice_sha256=sha(ticks.tobytes()))
    tmp = output.with_suffix('.partial')
    with tmp.open('wb') as file:
        np.savez_compressed(file,ticks=ticks,times=times,meta=json.dumps(meta,sort_keys=True))
    tmp.replace(output)
    return meta


def process(cache, out, folders, workers):
    cache.mkdir(parents=True,exist_ok=True)
    todo = daily_queries()
    bad, recs = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = {pool.submit(collect,cache,folders,day,times):day for day,times in todo.items()}
        for i,r in enumerate(as_completed(jobs),1):
            try:
                recs.append(r.result())
            except Exception as e:
                day = str(pd.Timestamp(jobs[r]*DAY,unit='ms').date())
                bad.append(day)
                print(day,type(e).__name__,str(e)[:180],flush=True)
            if i%15==0 or i==len(todo):
                print(i,'processed',len(recs),'verified',flush=True)
                if not recs:
                    for task in jobs:
                        task.cancel()
                    raise ValueError('No successful downloads')
    if bad:
        raise ValueError(bad)
    table = pd.DataFrame(recs).sort_values('day')
    keys = ['day','url','sha256','rows','first_id','last_id','day_id_gaps','requested','saved','slice_sha256']
    table[keys].to_csv(out,mode='x',index=False)
    print(table[['rows','requested','saved','day_id_gaps']].sum())


if __name__ == '__main__':
    assert __debug__
    p = argparse.ArgumentParser()
    p.add_argument('cache', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--archives',nargs='*',type=Path,default=[])
    p.add_argument('--workers',type=int,default=3)
    args=p.parse_args()
    process(args.cache,args.out,args.archives,args.workers)
