"""Past-only half-hour grid and price / flow covariates. Index k starts the first unseen bar."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import ROOT, START, STOP, MIN, read, utc

EARLY=utc('2022-12-01')
PRIMARY=utc('2023-12-01')
DAY=1440*MIN
LEVELS=['range','trend','compression']
BASE=['r1','r5','r15','r60','r240','span10','span60','span240','loc10','loc60','loc240',
      'efficiency','vs_quartile','unet5','unet15','unet60','uvol']
SIDE=['net5','net15','net60','vol','lag5','lag30','displacement']
CORE=BASE+['s'+v for v in SIDE]
FULL=CORE+['b'+v for v in SIDE]
PACK={'method':'gzip','compresslevel':7,'mtime':0}


def cents(x):
    a=x*100
    y=np.rint(a)
    assert np.isfinite(x).all() and abs(a-y).max()<1e-4
    return y.astype(np.int64)


def complete(a,k,n):
    misses=np.r_[0,np.cumsum(~(a[:,5]>0))]
    assert k.min()>=n
    return misses[k]-misses[k-n]==0


def limits(hi,lo,k,w):
    j=k[:,None]-np.arange(1,w+1)
    return hi[j].max(1),lo[j].min(1)


def benchmark(tops,bottoms,k,valid):
    """Reference excludes the completed hour being classified. Even/odd slots stay separate."""
    # k elements correspond to consecutive half-hours. Unusable hours are set to NaN.
    assert np.all(np.diff(k)==30)
    ratio=np.where(valid,tops/bottoms,np.nan)
    ref=np.full(len(k),np.nan)
    for phase in [0,1]:
        history=pd.Series(ratio[phase::2]).shift(1)
        ref[phase::2]=history.rolling(672,min_periods=640).quantile(.25,interpolation='linear').values
    return ref


def identify(p,s,b):
    hi,lo,c=cents(p[:,[2,3,4]]).T
    k=np.arange(60,len(p),30)
    h,l=limits(hi,lo,k,60)
    ref=benchmark(h,l,k,complete(p,k,60))
    take=(k>=(EARLY-661*DAY-START)//MIN)&(START+k*MIN<STOP-36*MIN)
    k,h,l,ref=[a[take] for a in (k,h,l,ref)]
    assert np.all(p[k,0]==START+k*MIN)
    recent_high,recent_low=limits(hi,lo,k,10)
    quiet=recent_high*500<=recent_low*501
    flow=complete(p,k,241)
    spot=complete(s,k-2,61)
    coin=complete(b,k-2,61)
    valid=np.isfinite(ref)
    reason=np.select([~flow,~valid,~quiet,~spot&~coin,~spot,~coin],
                     ['perp','history','active','both','spot','coin'],default='ready')
    grid=pd.DataFrame({'t':START+k*MIN,'status':reason})
    ok=reason=='ready'
    k,h,l,ref=[a[ok] for a in (k,h,l,ref)]
    movement=c[k[:,None]-1-np.arange(0,241,15)]
    net=movement[:,0]-movement[:,-1]
    length=np.abs(np.diff(movement,axis=1)).sum(1)
    er=net/np.maximum(1,length)
    group=np.where(h/l<=ref,2,np.where((length>0)&(np.abs(net)*5>=length*2),1,0))
    return grid,k,group,er,ref


def price_and_flow(k,p,s,b,er,ref):
    hi,lo,c=cents(p[:,[2,3,4]]).T
    x={}
    for w in [1,5,15,60,240]:
        x['r'+str(w)]=1e4*(c[k-1]/c[k-1-w]-1)
    for w in [10,60,240]:
        H,L=limits(hi,lo,k,w)
        x['span'+str(w)]=1e4*(H/L-1)
        x['loc'+str(w)]=np.divide(c[k-1]-L,H-L,out=np.full(len(H),.5),where=H!=L)
    x['efficiency']=er
    x['vs_quartile']=x['span60']-(ref-1)*1e4
    for tag,source,at in [('u',p,k),('s',s,k-2),('b',b,k-2)]:
        def idx(w):
            return at[:,None]+np.arange(-w,0)
        for w in (5,15,60):
            j=idx(w)
            vol=source[j,5].sum(1)
            x[tag+'net'+str(w)]=2*(source[j,7].sum(1)/vol)-1
        x[tag+'vol']=12*source[idx(5),5].sum(1)/vol
        if tag!='u':
            for w in (5,30):
                end=at-1
                aux_return=source[end,4]/source[end-w,4]
                um_return=p[end,4]/p[end-w,4]
                x[tag+'lag'+str(w)]=1e4*(aux_return-um_return)
            prices=source[j,4]/p[j,4]
            x[tag+'displacement']=1e4*(prices[:,-1]-prices.mean(1))
    assert set(FULL)==set(x)
    table=pd.DataFrame(x)[FULL]
    assert np.isfinite(table.to_numpy()).all()
    return table


def build(p,s,b):
    grid,k,state,er,ref=identify(p,s,b)
    frame=price_and_flow(k,p,s,b,er,ref)
    y=pd.DataFrame({'t':START+k*MIN,'i':k,'state':state})
    return pd.concat([y,frame],axis=1),grid


def input_report(frame,grid):
    kinds=['perp','history','active','both','spot','coin','ready']
    rows=[]
    for name,start,end in [('early',EARLY,PRIMARY),('primary',PRIMARY,STOP),('all_eval',EARLY,STOP),
                           ('before',EARLY-661*DAY,EARLY)]:
        a=grid[(grid.t>=start)&(grid.t<end)]
        q=frame[(frame.t>=start)&(frame.t<end)]
        assert (a.status=='ready').sum()==len(q)
        row={'period':name,'slots':len(a),**{key:(a.status==key).sum() for key in kinds}}
        row.update({lab:(q.state==j).sum() for j,lab in enumerate(LEVELS)})
        rows.append(row)
    return pd.DataFrame(rows)


if __name__=='__main__':
    assert __debug__
    cache,target=map(Path,sys.argv[1:])
    data,grid=build(*(read(cache,name) for name in ['perp','spot','coin']))
    target.mkdir(exist_ok=False)
    # Features are reproducible from the public archives and kept outside source control.
    data.to_csv(target/'features.csv.gz',index=False,compression=PACK)
    grid.to_csv(target/'calendar.csv.gz',index=False,compression=PACK)
    report=input_report(data,grid)
    report.to_csv(target/'coverage.csv',index=False)
    print(report.to_string(index=False))
