"""EL01: chronological screen. Calibrate frequency without ever reading outcomes."""
import json,sys
from pathlib import Path
import numpy as np
import pandas as pd
from archive import ROOT,series

MIN=60000
HOUR=60*MIN
START=pd.Timestamp('2021-12-01',tz='UTC').value//10**6
BREAK=pd.Timestamp('2023-12-01',tz='UTC').value//10**6
TEST=BREAK+24*HOUR
STOP=pd.Timestamp('2026-12-01',tz='UTC').value//10**6-75*MIN
ZIP=dict(method='gzip',mtime=0,compresslevel=5)


def bars(a):
    t=a[:,0].astype('int64')[::3]+15*MIN
    z=np.rint(a[:,1:5]*10000).astype('int64')
    np.testing.assert_allclose(z/10000,a[:,1:5],rtol=0,atol=1.e-10)
    op=z[::3,0]
    last=z[2::3,3]
    high=z[:,1].reshape(-1,3).max(1)
    low=z[:,2].reshape(-1,3).min(1)
    vol=np.rint(a[:,5:]*1.e6).astype('int64')
    np.testing.assert_allclose(vol/1.e6,a[:,5:],rtol=0,atol=1.e-9)
    v,buy=vol.reshape(-1,3,2).sum(1).T
    return pd.DataFrame(dict(t=t,r=(last-op)/op,quiet=(500*np.maximum(high-op,op-low)<op),
                             valid=(vol[:,0].reshape(-1,3)>0).all(1),vol=v,buy=buy))


def history(s,valid):
    return s.where(valid).shift().rolling(672,min_periods=660)


def cool(t,allow):
    picked=np.zeros(len(t),bool)
    next_free=0
    for i in np.flatnonzero(allow):
        if t[i]>=next_free:
            picked[i]=True
            next_free=t[i]+HOUR
    return picked


def make(b,e):
    assert b.t.equals(e.t) and (b.t.diff().dropna()==15*MIN).all()
    common=b.valid&e.valid
    br=np.sqrt(history(b.r**2,common).mean())
    er=np.sqrt(history(e.r**2,common).mean())
    strength=e.r.abs()/er.where(er>0)
    side=np.sign(e.r).astype(int)
    volume=history(e.vol,common).median()
    ready=common&br.notna()&er.notna()
    same=np.where(side>0,e.buy,e.vol-e.buy)
    candidate=ready&b.quiet&(strength>=1)&(e.vol>volume)&(100*same>=55*e.vol)
    train=(b.t>=START)&(b.t<BREAK)
    test=(b.t>=TEST)&(b.t<=STOP)
    thresholds={}
    for d in [1,-1]:
        sample=strength[candidate&train&(side==d)]
        thresholds[str(d)]=float(sample.nlargest(288).min()) if len(sample)>=288 else 1.
    eligible=candidate&(strength>=np.where(side>0,thresholds['1'],thresholds['-1']))
    grid=pd.DataFrame(dict(t=b.t,ready=ready,quiet=b.quiet,side=side,strength=strength,
                           candidate=candidate,eligible=eligible,btc=np.sign(b.r),flow=np.sign(2*b.buy-b.vol)))
    for name,flag in [('alert',eligible),('raw_alert',candidate)]:
        grid[name]=cool(b.t.values,flag&train)|cool(b.t.values,flag&test)
    grid=grid[(b.t>=START)&(b.t<=STOP)].copy()
    for col in set(grid)-{'t','strength'}:
        grid[col]=grid[col].astype('int8')
    assert grid.t.iloc[0]==START and grid.t.iloc[-1]==STOP
    return grid,thresholds


def run(cache,out):
    g,levels=make(*[bars(series(cache,k)) for k in ('bt5','et5')])
    out.mkdir(exist_ok=False)
    g.to_csv(out/'grid.csv.gz',index=False,compression=ZIP)
    (out/'thresholds.json').write_text(json.dumps(levels,sort_keys=True,allow_nan=False)+'\n')
    z=g[(g.t<BREAK)|(g.t>=TEST)]
    counts=z.groupby([np.where(z.t<BREAK,'calibration','evaluation'),z.side])[['candidate','eligible','alert','raw_alert']].sum()
    counts.to_csv(out/'counts.csv',index_label=['period','side'])
    print(levels,counts,sep='\n')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
