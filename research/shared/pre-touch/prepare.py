"""Rebuild the point-in-time grids from the recorded public archives."""
from collections import Counter
import csv
import io
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

from collect import files
from market import START, STOP, MIN, ROOT, utc, sha, download, unpack

N = (STOP-START)//MIN
BEGIN = utc('2022-01-01')
HISTORY = utc('2023-06-01')
TEST = utc('2023-12-01')
DAY = 1440*MIN


def baseline(cache):
    """Validate the pinned raw files even if an external normalized array exists."""
    totals = Counter()
    folder = cache/'raw'
    folder.mkdir(parents=True,exist_ok=True)
    with (ROOT/'sources.csv').open() as f:
        for rec in csv.DictReader(f):
            tag,m = rec['tag'],rec['month']
            path,_ = download(folder,tag,m,rec)
            arr = path.with_suffix('.npy')
            if not arr.exists():
                data,meta = unpack(path,tag,m)
                assert all(str(v)==rec[k] for k,v in meta.items())
                np.save(arr,data,allow_pickle=False)
            assert sha(np.load(arr,allow_pickle=False).tobytes()) == rec['normalized']
            totals[tag] += 1
    assert set(totals.values()) == {61} and len(totals) == 4
    return dict(totals)


def load_blob(cache,row):
    path = cache/'extra'/f"{row['kind']}-{row['date']}.zip"
    if row['sha256']=='absent':
        return None
    blob=path.read_bytes()
    assert len(blob)==int(row['bytes']) and sha(blob)==row['sha256'], path
    name=row['url'].split('/')[-1]
    with ZipFile(io.BytesIO(blob)) as z:
        assert z.namelist()==[name[:-4]+'.csv']
        return z.read(z.namelist()[0])


def metrics(raw,day):
    df=pd.read_csv(io.BytesIO(raw),usecols=['create_time','symbol','sum_open_interest','count_long_short_ratio'],
                   float_precision='round_trip',dtype={'create_time':'string'})
    assert df.symbol.eq('BTCUSDT').all()
    t=pd.to_datetime(df.create_time,utc=True,format='%Y-%m-%d %H:%M:%S',errors='coerce')
    stamp=t.astype('int64').to_numpy()//1000000
    base=utc(day)
    values=df[['sum_open_interest','count_long_short_ratio']].apply(pd.to_numeric,errors='coerce').to_numpy(float)
    ok=(stamp>=base)&(stamp<base+DAY)&(stamp%(5*MIN)==0)
    valid=(values>0).all(1)&np.isfinite(values).all(1)
    q=Counter(rows=len(df),off_grid=int((~ok).sum()),bad_data=int((ok&~valid).sum()),
              unsorted=int(np.any(np.diff(stamp)<0)))
    out=np.full((288,2),np.nan)
    good=ok&valid
    index=(stamp[good]-base)//(5*MIN)
    dup=np.bincount((stamp[ok]-base)//(5*MIN),minlength=288)>1
    out[index]=values[good]
    # Suppress every repeated timestamp, including identical duplicates.
    out[dup]=np.nan
    q['duplicate_slots']=int(dup.sum())
    q['usable']=int(np.isfinite(out[:,0]).sum())
    return out,q


def premium(raw,month):
    f=pd.read_csv(io.BytesIO(raw),header=None,skiprows=int(not raw[:1].isdigit()),
                  usecols=[0,1,2,3,4,6],float_precision='round_trip')
    base=utc(month+'-01')
    end=utc(str(pd.Period(month,freq='M')+1)+'-01')
    a=np.full((end-base)//MIN,np.nan)
    t=f[0].to_numpy('int64')
    assert ((t>=base)&(t<end)&(t%MIN==0)).all()
    assert np.all(np.diff(t)>0)
    ok=(f[6]==t+MIN-1)&(f[3]<=f[[1,4]].min(axis=1))&(f[2]>=f[[1,4]].max(axis=1))
    ok &= np.isfinite(f.to_numpy()).all(1)
    a[(t[ok]-base)//MIN]=f[4].values[ok]
    return a,Counter(rows=len(f),usable=int(ok.sum()))


def rebuild(cache, manifest, destination):
    assert __debug__
    destination.mkdir(exist_ok=False)
    b=baseline(cache)
    with manifest.open() as f:
        rows=list(csv.DictReader(f))
    assert [(r['kind'],r['date'],r['url']) for r in rows]==list(files())
    positions=np.full((N//5,2),np.nan)
    prem=np.full(N,np.nan)
    group={'metrics':Counter(),'premium':Counter()}
    for r in rows:
        raw=load_blob(cache,r)
        kind,date=r['kind'],r['date']
        if raw is None:
            group[kind]['missing']+=1
            continue
        if kind=='metrics':
            a,q=metrics(raw,date)
            offset=(utc(date)-START)//(5*MIN)
            positions[offset:offset+len(a)]=a
        else:
            a,q=premium(raw,date)
            offset=(utc(date+'-01')-START)//MIN
            prem[offset:offset+len(a)]=a
        group[kind].update(q)
        group[kind]['zips']+=1
    report={'public_months':b,'archives':group,'grids':{}}
    for key,a in [('positions',positions),('premium',prem)]:
        np.save(destination/key,a,allow_pickle=False)
        report['grids'][key]=sha(a.tobytes())
    text=json.dumps(report,indent=2,sort_keys=True)+'\n'
    (destination/'inputs.json').write_text(text)
    print(text)


def load_grids(folder):
    for key,digest in json.loads((ROOT/'inputs.json').read_text())['grids'].items():
        a=np.load(folder/(key+'.npy'),allow_pickle=False)
        assert sha(a.tobytes())==digest
        yield a


if __name__=='__main__':
    rebuild(*map(Path,sys.argv[1:]))
