"""Convert verified daily snapshots into thirty-second cells and lagged decision features."""
import csv
from hashlib import sha256
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd
from market import utc, MIN, STOP
from inputs import DAY, PRIMARY, PACK
from fit import source
from depth.acquire import DAYS

EPOCH = utc('2023-01-01')
K = 30_000
NEW = ['near','broad','near_change','broad_change','size','size_change','share','interaction']


def daily(cache,record):
    day = record['day']
    book = np.full((2880,5),np.nan,dtype='<f8')
    def done(rows,snapshots,rejected,collisions,kept):
        return book,dict(day=day,rows=rows,snapshots=snapshots,rejected=rejected,
                   collisions=collisions,kept=kept,normalized=sha256(book.tobytes()).hexdigest())
    if record['status']!='ok':
        assert record['status'] in ['no_checksum','no_zip']
        return done(0,0,0,0,0)
    path = cache/Path(record['url']).name
    assert path.stat().st_size==int(record['bytes'])
    assert sha256(path.read_bytes()).hexdigest()==record['sha256']
    with ZipFile(path) as archive:
        assert archive.namelist()==[path.stem+'.csv']
        with archive.open(archive.namelist()[0]) as file:
            f = pd.read_csv(file,float_precision='round_trip')
    assert f.columns.tolist()==['timestamp','percentage','depth','notional']
    if not len(f):
        return done(0,0,0,0,0)
    levels = [-1,1,-5,5]
    present = f[f.percentage.isin(levels)].copy()
    ticks = np.sort(f.timestamp.unique())
    assert len(ticks)>0
    times = pd.to_datetime(ticks,format='%Y-%m-%d %H:%M:%S',utc=True).asi8//1_000_000
    sec = times-utc(day)
    assert sec.min()>=0 and sec.max()<DAY and np.all(np.diff(times)>0), day
    row = np.searchsorted(ticks,present.timestamp.values)
    cols = np.array([0,1,2,3],int)
    lookup = dict(zip(levels,cols))
    column = present.percentage.map(lookup).to_numpy()
    encoded = row*4+column
    counts = np.bincount(encoded,minlength=len(times)*4).reshape(-1,4)
    unique = (counts==1).all(1)
    data = np.full((len(ticks),4,2),np.nan)
    data[row,column] = present[['depth','notional']].values
    q = data[:,:,0]
    n = data[:,:,1]
    ok = unique & (data>0).all((1,2)) & np.isfinite(data).all((1,2))
    ok &= (q[:,2:]>=q[:,:2]).all(1)
    ok &= n[:,0]*q[:,1]<n[:,1]*q[:,0]
    slots = sec//K
    # Only complete timestamps qualify. For intra-cell collisions, keep the latest qualifying one.
    keep = np.flatnonzero(ok)
    chosen = keep[np.flatnonzero(np.r_[np.diff(slots[keep])!=0,True])] if len(keep) else keep
    book[slots[chosen],0] = times[chosen]
    book[slots[chosen],1:] = q[chosen]
    return done(len(f),len(ticks),int((~ok).sum()),len(keep)-len(chosen),len(chosen))


def panel(cache,sources,out):
    with sources.open() as f:
        rows = list(csv.DictReader(f))
    assert [rec['day'] for rec in rows]==DAYS
    values = np.empty((2880*len(DAYS),5),dtype='<f8')
    audit = []
    with ThreadPoolExecutor(2) as pool:
        for j,(part,meta) in enumerate(pool.map(lambda r:daily(cache,r),rows)):
            values[2880*j:2880*(j+1)] = part
            audit.append(meta)
            if (j+1)%250==0:
                print('processed',j+1,flush=True)
    frame = pd.DataFrame(audit)
    frame.to_csv(out/'quality.csv',index=False)
    print(frame[['rows','snapshots','rejected','collisions','kept']].sum().to_string(),flush=True)
    return values


def signals(book,t,flow):
    until = (t-2*MIN-EPOCH)//K
    assert (until>60).all() and (until<=len(book)).all()
    seg = book[until[:,None]+np.arange(-60,0)]
    ok = np.isfinite(seg[:,:,0])
    assert np.all(~ok | (seg[:,:,0]<(t-2*MIN)[:,None]))
    assert np.all(~ok | (seg[:,:,0]>=(t-32*MIN)[:,None]))
    recent = ok[:,-10:].sum(1)
    prior = ok[:,:-10].sum(1)
    fresh = ok[:,-2:].any(1)
    state = np.select([~fresh,recent<8,prior<40],['stale','thin5','thin25'],default='ready')
    b1,a1,b5,a5 = [seg[:,:,j] for j in range(1,5)]
    X = np.stack([(b1-a1)/(b1+a1),(b5-a5)/(b5+a5),np.log(b1+a1),np.log(b5+a5)],axis=2)
    now = np.nansum(X[:,-10:],axis=1)/np.maximum(1,recent)[:,None]
    prev = np.nansum(X[:,:-10],axis=1)/np.maximum(1,prior)[:,None]
    change = now-prev
    out = np.column_stack([now[:,:2],change[:,:2],now[:,2],change[:,2],now[:,2]-now[:,3],
                           change[:,2]*flow])
    out[state!='ready'] = np.nan
    return state,out


def collect(raw, book, output, derived):
    eligible = raw[(raw.t>=PRIMARY-301*DAY)&(raw.t<STOP)].reset_index(drop=True)
    t = eligible.t.values
    flow = eligible.unet5.values
    today,x = signals(book,t,flow)
    yesterday,y = signals(book,t-DAY,flow)
    keep = (today=='ready')&(yesterday=='ready')
    table = pd.DataFrame(dict(t=t,current=today,previous=yesterday,usable=keep.astype(int)))
    table.to_csv(output/'availability.csv.gz',index=False,compression=PACK)
    extended = pd.concat([eligible,pd.DataFrame(x,columns=['d_'+s for s in NEW]),
                          pd.DataFrame(y,columns=['y_'+s for s in NEW])],axis=1).loc[keep]
    assert np.isfinite(extended.values).all()
    target = derived/'depth.csv.gz'
    extended.to_csv(target,index=False,mode='x',compression=PACK)
    (output/'depth.digest').write_text(sha256(target.read_bytes()).hexdigest()+'  depth.csv.gz\n')
    sel = t>=PRIMARY
    print('evaluation',sel.sum(),'today',np.sum(sel&(today=='ready')),'matched',np.sum(sel&keep))


if __name__=='__main__':
    assert __debug__
    cache, sources, derived, out = map(Path,sys.argv[1:])
    out.mkdir(exist_ok=False)
    data = panel(cache,sources,out)
    collect(source(derived,'feature.digest'),data,out,derived)
