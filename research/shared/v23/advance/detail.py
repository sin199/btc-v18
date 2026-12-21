"""Collect deduplicated minute boundaries for the four archived frequency tracks."""
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from pathlib import Path
import argparse
import io
import time
from zipfile import ZipFile
from urllib.error import URLError

from cadence import data, check, HERE, STEP, np, pd
from model import first_touch
from history import cached,hashof,DAY
from evidence import MINUTE, validated, COLUMNS
from collect import extract, source


def read():
    check('CADENCE.sha256')
    df=pd.read_csv(HERE/'calls.csv',float_precision='round_trip')
    keys={}
    valid=[]
    for (year,venue),g in df.groupby(['year','venue']):
        b=data(year,venue)
        steps,sides=first_touch(b)
        for i in g.i:
            good=b.volume.iloc[i+1:i+13].min()>0
            valid.append(good)
            k=steps[i]
            if good and (k==3 or (k>3 and sides[i]==2)):
                key=venue,int(b.t.iat[i]+(k-1)*STEP)
                keys[key]=b.iloc[i+k,1:5].to_numpy()
    assert df.index.equals(df.sort_values(['year','venue','i']).index)
    df['valid']=valid
    return df,keys


def batch(cache,job):
    venue,ts=job
    trace=[]
    if venue=='bn':
        name='BTCUSDT-1m-'+str(pd.Timestamp(ts[0],unit='ms').date())
        urls=['https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/1m/'+name+'.zip']
    else:
        base=source('okx',ts[-1])[0].split('&after=')[0]
        urls=[base+f'&after={ts[-1]+STEP+extra*MINUTE}&limit={int((ts[-1]-ts[0])/MINUTE)+5+extra}'
              for extra in [0,5,15,30]]
    for url in urls:
        try:
            raw=cached(cache,url)
            sha,official=hashof(raw),''
            if venue=='bn':
                official=cached(cache,url+'.CHECKSUM').decode().split()[0]
                assert sha==official
                with ZipFile(io.BytesIO(raw)) as z:
                    frame=pd.read_csv(z.open(name+'.csv'),header=None,dtype=str)
                rows=frame[frame[0].str.isdigit()].values
            else:
                rows=extract(venue,ts[0],raw,None,url)[0]
            index={int(r[0]):r[:5] for r in rows}
            output=[(venue,t,*index[u]) for t in ts for u in range(t,t+STEP,MINUTE)]
            records=[(venue,t,url,sha,official,'ok') for t in ts]
            return records,output,trace
        except (URLError,TimeoutError,KeyError,ValueError) as error:
            trace.append((url,str(error)))
    return [(venue,t,urls[-1],'','','missing') for t in ts],[],trace


def run(out,cache):
    df,keys=read()
    jobs=[]
    for k,t in sorted(keys):
        if jobs and jobs[-1][0]==k:
            first=jobs[-1][1][0]
            if (k=='bn' and t//DAY==first//DAY) or (k=='okx' and t-first<=255*MINUTE):
                jobs[-1][1].append(t)
                continue
        jobs.append((k,[t]))
    print(len(keys),'windows',len(jobs),'batches',sum(~df.valid),'missing outcomes',flush=True)
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        results=list(pool.map(lambda job:batch(cache,job),jobs))
    out.mkdir(parents=True,exist_ok=False)
    for file,cols,rows in zip(['sources','bars','retry'],
        [['venue','parent','url','response_sha256','official_sha256','status'],COLUMNS,['url','failure']],zip(*results)):
        pd.DataFrame([r for group in rows for r in group],columns=cols).to_csv(out/(file+'.csv'),index=False)
    print(validated(out,keys)[1].status.value_counts())


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('cache',type=Path)
    args=p.parse_args()
    run(args.out,args.cache)
