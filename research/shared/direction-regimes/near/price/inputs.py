"""Earlier BTC futures months. Preserve zero-volume episodes as unavailable."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from near.archive import HERE,pinned,check,fingerprint,obtain
from near.inputs import MIN,DAY,utc,raw,ticks,csv

ROOT=HERE/'price'
START=utc('2023-07-01')
FIRST=utc('2023-08-01')
TEST=utc('2023-12-01')
END=utc('2026-06-01')
BLOCKS=[utc(s) for s in ('2023-12-01','2024-06-01','2024-12-01','2025-06-01','2025-12-01','2026-06-01')]
BASE=['move15','flow15','move1','flow1']
FULL=BASE+['move2','flow2']


def months():
    manifest=pd.read_csv(pinned('sources.csv'),keep_default_na=False)
    use=(manifest.month>='2023-07')&(manifest.month<='2026-05')&manifest.tag.isin(['mark','fee','perp'])
    sub=manifest[use].reset_index(drop=True)
    check(len(sub)==105 and not sub.duplicated(['tag','month']).any(),'35 months')
    return sub


def load(cache,wanted):
    for r in months().itertuples():
        if r.tag not in wanted:
            continue
        file=cache/(r.tag+'-'+r.month+'.zip')
        check(fingerprint(file)==r.sha256,'changed parent market')
        f=raw(file)
        check(len(f)==r.rows,r.month)
        yield r.tag,r.month,f


def download(cache):
    cache.mkdir(parents=True,exist_ok=True)
    for r in months().itertuples():
        obtain(cache,(r.tag,r.month,r.url,r.sha256))


def candles(cache):
    frames=[]
    for _,_,f in load(cache,['perp']):
        check((f.close_time==f.open_time+MIN-1).all(),'bad close')
        frames.append(f)
    table=pd.concat(frames,ignore_index=True)
    check(np.array_equal(table.open_time,np.arange(START,END,MIN)),'kline grid')
    a=ticks(table[['open','high','low','close']],100)
    v=ticks(table[['volume','taker_buy_volume']],1000)
    check((v>=0).all() and (v[:,1]<=v[:,0]).all() and (a[:,2]>0).all() and
          (a.min(1)==a[:,2]).all() and (a.max(1)==a[:,1]).all(),'bad kline')
    return np.column_stack((a,v,table['count'].to_numpy('int64')))


def share(sums):
    vol=sums[:,0]
    return np.divide(2*sums[:,1]-vol,vol,where=vol>0,out=np.zeros(len(vol),float))


def make(k,t):
    j=(t-START)//MIN
    a=k[j[:,None]+np.arange(-15,0)]
    now=k[j]
    nxt=k[j+1]
    quiet=a[:,-10:,1].max(1)*500<=a[:,-10:,2].min(1)*501
    before=(a[:,:,4]>0).all(1)&(now[:,4]>0)
    later=nxt[:,4]>0
    close=a[:,-1,3]
    ready=(np.maximum(now[:,1],nxt[:,1])*500<close*501)&(np.minimum(now[:,2],nxt[:,2])*500>close*499)
    return pd.DataFrame(dict(t=t,prior_close=close,quiet=quiet*1,before=before*1,later=later*1,
                        untouched=(before&later&ready)*1,
                        move15=10000*(close/a[:,0,0]-1),flow15=share(a[:,:,4:6].sum(1)),
                        move1=10000*(now[:,3]/now[:,0]-1),flow1=share(now[:,4:6]),
                        move2=10000*(nxt[:,3]/nxt[:,0]-1),flow2=share(nxt[:,4:6])))


def training(f,k,start):
    a=int((pd.Timestamp(start,unit='ms',tz='UTC')-pd.DateOffset(months=4)).value//10**6)
    keep=(f.t>=a)&(f.t+37*MIN<=start-DAY)&(f.quiet==1)&(f.before==1)&(f.later==1)
    times=f.loc[keep,'t'].to_numpy()
    cells=(times[:,None]-START)//MIN+np.array([3,6,33,36])
    check((START+(cells+1)*MIN<=start-DAY).all(),'unclosed label')
    ok=(k[cells,4]>0).all(1)
    values=k[cells,0]
    diff=values[:,2:]-values[:,:2]
    return pd.DataFrame(dict(block=start,t=times[ok],up=(diff[ok]>0).all(1)*1,down=(diff[ok]<0).all(1)*1))


def build(cache,out):
    out.mkdir()
    k=candles(cache)
    t=np.arange(FIRST+7*MIN,END-37*MIN+1,15*MIN)
    f=make(k,t)
    labels=pd.concat([training(f,k,start) for start in BLOCKS[:-1]],ignore_index=True)
    check(labels.t.is_unique,'training windows overlap')
    csv(f,out/'rows.csv.gz')
    csv(labels,out/'train.csv.gz')
    csv(months(),out/'archives.csv')
    print('potential clocks',len(t),'training samples',labels.groupby('block').size().tolist())


if __name__=='__main__':
    {'build':build,'download':download}[sys.argv[1]](*map(Path,sys.argv[2:]))
