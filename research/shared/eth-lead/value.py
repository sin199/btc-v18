"""Minute proxy prices and conservative BTC lead diagnostics for the locked screen."""
from pathlib import Path
import sys,subprocess
import pandas as pd
import numpy as np
from archive import ROOT,series
from screen import TEST,STOP,MIN,HOUR,ZIP

def compare(a,b):
    x=a.reshape(-1,5,7)
    assert np.array_equal(x[:,0,0],b[:,0])
    agg=np.column_stack([x[:,0,1],x[:,:,2].max(1),x[:,:,3].min(1),x[:,4,4],
                         x[:,:,5].sum(1),x[:,:,6].sum(1)])
    diff=abs(agg-b[:,1:])>1.e-7
    names=['open','high','low','close','volume','buy']
    ids=np.flatnonzero(diff.any(1))
    table=pd.DataFrame({'open_time':b[ids,0].astype('int64')})
    table['utc']=pd.to_datetime(table.open_time,unit='ms',utc=True)
    table['fields']=['/'.join(np.array(names)[diff[i]]) for i in ids]
    for j,name in enumerate(names):
        table[name+'_5m']=b[ids,j+1]
        table[name+'_1m']=agg[ids,j]
    return table


def touch(px,hi,lo):
    return hi*500>=px*501, lo*500<=px*499


def path(j,d,prices,active):
    op,hi,lo,c=prices
    old=c[j-1]
    x=j[:,None]+np.arange(d)
    up,dn=touch(old[:,None],hi[x],lo[x])
    i=j+d
    t=i[:,None]+np.arange(30)
    valid=active[x].all(1)&active[t].all(1)
    a,b=touch(op[i,None],hi[t],lo[t])
    u,v=[np.column_stack([r,np.ones(len(t),bool)]).argmax(1) for r in (a,b)]
    elapsed=np.minimum(u,v)
    late=(up|dn).any(1)&valid
    first=np.select([~valid,elapsed==30,u==v,u<v],[3,0,2,1],default=-1)
    lead=np.where(valid&(elapsed<30),elapsed,-1)
    return late,first,lead


def ledger(g,a,fees,issues,d):
    z=g.copy()
    t=z.t.values
    side=z.side.values
    z['delay']=d
    j=np.searchsorted(a[:,0],t)
    assert (t==a[j,0]).all()
    cents=np.rint(a[:,1:5].T*100).astype('int64')
    np.testing.assert_allclose(cents/100,a[:,1:5].T,atol=1.e-8,rtol=0)
    active=a[:,5]>0
    bad=issues.open_time.values
    z['flagged']=(np.searchsorted(bad,t+65*MIN,side='right')>np.searchsorted(bad,t-15*MIN)).astype(int)
    late,first,lead=path(j,d,cents,active)
    z['late']=late.astype(int)
    z['first']=first
    z['lead']=lead
    opportunity=~late&(abs(first)==1)&(lead>=5)
    z['opportunity']=opportunity.astype(int)
    z['strict']=(opportunity&(first==side)).astype(int)
    i=j+d
    op=cents[0]/100
    z['entry']=x=np.where(active[i],op[i],np.nan)
    ft=np.rint(fees[:,0]/HOUR).astype('int64')*HOUR
    idx=np.searchsorted(a[:,0],ft)-1
    assert idx[0]==-1 and (a[idx[1:],0]+MIN==ft[1:]).all()
    payment=np.where(active[idx[1:]],fees[1:,2]*a[idx[1:],4],np.nan)
    ft=ft[1:]
    for h in [15,30,60]:
        k=i+h
        z[f'exit{h}']=y=np.where(active[k],op[k],np.nan)
        z[f'right{h}']=((y-x)*side>0).astype(int)
        ix=np.searchsorted(ft,a[i,0],side='right')
        past=np.searchsorted(ft,a[k,0],side='right')
        assert ((past-ix<=1)&(past>=ix)).all()
        cash=np.where(ix==past,0.,np.r_[payment,0.][ix])
        valid=(side!=0)&np.isfinite(y)&np.isfinite(x)
        z[f'gross{h}']=gross=np.where(valid,1.e4*side*(y-x)/x,np.nan)
        z[f'fund{h}']=fund=np.where(valid,1.e4*side*cash/x,np.nan)
        for label,fee in [('net',7),('stress',15)]:
            z[label+str(h)]=gross-fund-fee*(1+y/x)
    return z


def run(cache,out):
    for f in ['PLAN','INPUTS','LOCK']:
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=ROOT,check=True)
    g=pd.read_csv(ROOT/'locked/grid.csv.gz')
    g=g[(g.t>=TEST)&(g.t<=STOP)&(g.ready==1)&(g.quiet==1)].copy()
    g=g.drop(columns=['quiet','ready','strength']).reset_index(drop=True)
    a=series(cache,'bt1')
    fees=series(cache,'fees')
    issues=compare(a,series(cache,'bt5'))
    frame=pd.concat([ledger(g,a,fees,issues,d) for d in [1,5]],ignore_index=True)
    out.mkdir(exist_ok=False)
    issues.to_csv(out/'mismatch.csv',index=False)
    frame.to_csv(out/'ledger.csv.gz',index=False,compression=ZIP,float_format='%.12g')
    print(len(frame),'rows',len(issues),'source differences')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
