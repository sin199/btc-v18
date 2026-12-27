"""Causal 20 bp depth inputs. All times internal UTC milliseconds, all volumes in BTC."""
from pathlib import Path
from zipfile import ZipFile
import sys
import numpy as np
import pandas as pd

from near.archive import check, verified, pinned

MIN = 60000
DAY = 1440 * MIN
LAGS = (180, 360)
PACK = dict(method='gzip', compresslevel=6, mtime=0)


def utc(date):
    return pd.Timestamp(date, tz='UTC').value // 1000000


START, BEGIN, LIMIT, TEST, END = [utc(d) for d in
    ('2026-01-01','2026-02-01','2026-05-31','2026-06-01','2026-12-01')]


def csv(frame, file):
    frame.to_csv(file, index=False, float_format='%.14g', mode='x',
                 compression=PACK if str(file).endswith('.gz') else None)


def raw(path):
    with ZipFile(path) as z:
        check(len(z.namelist()) == 1, path.name)
        with z.open(z.namelist()[0]) as f:
            return pd.read_csv(f, float_precision='round_trip')


def ticks(x, scale):
    a = x.to_numpy(dtype=float)*scale
    check(np.isfinite(a).all() and np.max(abs(a-np.rint(a))) < .0001, 'tick size')
    return np.rint(a).astype('int64')


def bars(cache):
    rows = [raw(f) for _,_,f in verified(cache, ['perp'])]
    table = pd.concat(rows, ignore_index=True)
    at = table.open_time.to_numpy('int64')
    check(np.array_equal(at,np.arange(START,END,MIN)), 'minute grid')
    check(np.array_equal(table.close_time.to_numpy(), at+MIN-1), 'incomplete minute')
    a = ticks(table[['open','high','low','close']],100)
    v = ticks(table[['volume','taker_buy_volume']],1000)
    check((v[:,0] > 0).all() and (v[:,1] >= 0).all() and (v[:,1] <= v[:,0]).all(), 'volume')
    check((a[:,2]>0).all() and (a[:,1]==a.max(1)).all() and (a[:,2]==a.min(1)).all(),'bar')
    return np.column_stack((a,v,table['count'].to_numpy('int64')))


def unpack(df, day):
    """Never combine different timestamps, select among duplicate levels, or fill an unavailable side."""
    check(df.columns.tolist()==['timestamp','percentage','depth','notional'], 'depth header')
    stamp = np.sort(df.timestamp.unique())
    times = pd.to_datetime(stamp, format='%Y-%m-%d %H:%M:%S', utc=True).asi8//1000000
    check(((times>=utc(day))&(times<utc(day)+DAY)).all(), day)
    levels = [-1.,-.2,.2,1.]
    sub = df[df.percentage.isin(levels)]
    i = np.searchsorted(stamp, sub.timestamp.to_numpy())
    j = sub.percentage.map(dict(zip(levels,range(4)))).to_numpy('int64')
    count = np.bincount(4*i+j, minlength=4*len(times)).reshape(-1,4)
    x = np.full((len(times),4,2),np.nan)
    x[i,j] = sub[['depth','notional']].to_numpy()
    q, cash = x[:,:,0], x[:,:,1]
    complete = (count==1).all(1)
    positive = complete & (x>0).all((1,2)) & np.isfinite(x).all((1,2))
    nested = positive & (x[:,0]>=x[:,1]).all(1) & (x[:,3]>=x[:,2]).all(1)
    with np.errstate(divide='ignore',invalid='ignore'):
        p = cash/q
    keep = nested & (p[:,0]<=p[:,1]) & (p[:,1]<p[:,2]) & (p[:,2]<=p[:,3])
    info = dict(day=day, rows=len(df), stamps=len(times), has_near=int((count[:,1:3]>0).all(1).sum()),
                absent_or_duplicate=int((~complete).sum()), numeric=int((complete&~positive).sum()),
                nesting=int((positive&~nested).sum()), ordering=int((nested&~keep).sum()),
                complete=int(keep.sum()))
    q,p = q[keep],p[keep]
    wide = (q[:,0]-q[:,3])/(q[:,0]+q[:,3])
    close = (q[:,1]-q[:,2])/(q[:,1]+q[:,2])
    return info,times[keep],np.column_stack((wide,close,(p[:,0]+p[:,3])/2,(p[:,1]+p[:,2])/2))


def depth(cache):
    meta,stamps,rows=[],[],[]
    for _,day,file in verified(cache, ['book']):
        df = raw(file) if file else pd.DataFrame(columns=['timestamp','percentage','depth','notional'])
        info,t,x = unpack(df,day)
        meta.append(dict(missing=int(file is None),**info))
        stamps.append(t)
        rows.append(x)
    t = np.concatenate(stamps)
    check((np.diff(t)>0).all(), 'clock order')
    return pd.DataFrame(meta), t, np.concatenate(rows)


def average(t,x,lo,hi):
    """Half-open interval. Local sums avoid precision loss in a long running total."""
    a,b = np.searchsorted(t,lo),np.searchsorted(t,hi)
    m = b-a
    idx = np.flatnonzero(m)
    y = np.full((len(m), x.shape[1]),np.nan)
    if len(idx):
        join = np.column_stack((a[idx],b[idx])).ravel()
        # Subset reduction handles an exclusive endpoint equal to len(x).
        full = np.vstack((x,np.zeros((1,x.shape[1]))))
        y[idx] = np.add.reduceat(full,join,axis=0)[::2]/m[idx,None]
    last = np.full(len(m),-1,'int64')
    last[idx] = t[b[idx]-1]
    return m,last,y


def windows(t,x,anchors):
    a,_,prior = average(t,x,anchors-120000,anchors)
    b,last,latest = average(t,x,anchors,anchors+60000)
    stale = (b>0) & (last<anchors+15000)
    ok = (a>=2) & (b>=1) & ~stale
    check(((last[ok]-anchors[ok]>=15000)&(last[ok]-anchors[ok]<60000)).all(), 'cutoff')
    near = latest[:,1]-latest[:,0]
    return dict(n_prior=a,n_now=b,last_s=np.where(b>0,(last-anchors)//1000,-1),ok=ok,
                i=latest[:,0],di=latest[:,0]-prior[:,0],mid=latest[:,2],
                extra=near,dextra=near-(prior[:,1]-prior[:,0]),tilt=10000*(latest[:,3]/latest[:,2]-1),
                direct=latest[:,1])


def venue(t, k):
    offset = (t - START)//MIN
    old = k[offset[:,None]+np.arange(-15,0)[None,:]]
    new = k[offset]
    recent = old[:,-10:]
    quiet = recent[:,:,1].max(axis=1)*500 <= recent[:,:,2].min(axis=1)*501
    return dict(quiet=quiet, prior_close=old[:,-1,3], now_close=new[:,3],
                move15=10000*(old[:,-1,3]/old[:,0,0]-1),
                flow15=2*old[:,:,5].sum(1)/old[:,:,4].sum(1)-1,
                move1=10000*(new[:,3]/new[:,0]-1), flow1=2*new[:,5]/new[:,4]-1)


def candidate(t,k,stamps,x):
    features = venue(t,k)
    today = windows(stamps,x,t)
    yesterday = windows(stamps,x,t-DAY)
    f = pd.DataFrame(dict(t=t, **features, **today))
    # Minute prices use cents, depth notional per BTC uses USDT.
    f['loc'] = 10000*(f.mid*100/f.now_close-1)
    f = f.drop(columns='mid')
    for key in ('ok','n_prior','n_now','last_s','extra','dextra','tilt'):
        f['y_'+key]=yesterday[key]
    f['valid'] = f.quiet & f.ok & f.y_ok
    for col in ('ok','y_ok','quiet','valid'):
        f[col] = f[col].astype(int)
    return f


def merged():
    old = pd.read_csv(pinned('locked/calls.csv.gz'))
    late = pd.read_csv(pinned('phase/locked/calls15.csv.gz'))
    for frame,off in ((old,0),(late,15)):
        check((frame.t % (30*MIN) == off*MIN).all(), 'legacy phase')
    f = pd.concat([old[old.common==1], late], ignore_index=True)[['t','G','G_act']]
    f = f[(f.t>=BEGIN)&(f.t+37*MIN<=END)].sort_values('t').reset_index(drop=True)
    f['phase'] = (f.t//MIN%30).astype(int)
    check(f.t.is_unique and f.G.ne(0).all(), 'duplicate or unscored G')
    for off,tag in [(0,'quality'),(15,'transfer')]:
        prior = pd.read_csv(pinned('spot/'+tag+'/locked/decisions.csv'))
        source = prior[(prior.t>=BEGIN)&(prior.t+37*MIN<=END)][['t','G']]
        now = f[(f.G_act==1)&(f.phase==off)][['t','G']]
        check(source.reset_index(drop=True).equals(now.reset_index(drop=True)), 'changed legacy list')
    f['gs'] = np.sign(f.G)
    return f


def labels(f,k):
    # Only the training rows may reach this function.
    t = f.t.to_numpy()
    check((t>=BEGIN).all() and (t+37*MIN<=LIMIT).all(), 'training boundary')
    index = (t-START)//MIN
    diff = np.column_stack([k[index+d+30,0]-k[index+d,0] for d in (3,6)])
    return pd.DataFrame(dict(t=t,up=(diff>0).all(1).astype(int),down=(diff<0).all(1).astype(int)))


def run(cache, out):
    out.mkdir()
    audit,stamps,x = depth(cache)
    csv(audit,out/'days.csv')
    k=bars(cache)
    old=merged()
    tt=np.arange(BEGIN+7*MIN,END-37*MIN+1,15*MIN,dtype='int64')
    for tag,a in [('core',old.t.to_numpy()),('new',tt)]:
        f = candidate(a,k,stamps,x)
        if tag=='core':
            check(f.quiet.eq(1).all(), 'G eligibility mismatch')
            f = f.merge(old,on='t',validate='1:1')
        train=(f.t+37*MIN<=LIMIT)&(f.valid==1)
        y=labels(f[train],k)
        csv(y,out/(tag+'_train.csv.gz'))
        csv(f,out/(tag+'.csv.gz'))
        test=f[(f.t>=TEST)&(f.quiet==1)]
        print(tag,'train',train.sum(),'test',len(test),'complete',test.valid.sum(),flush=True)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
