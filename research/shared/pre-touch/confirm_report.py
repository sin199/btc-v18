"""Re-anchor every evaluation to when the confirmation could be acted on."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from market import ROOT,START,MIN,read
from forecast import PACK,cents
from observe import path
from score import MONTHS,SPANS,covering,ratio

COMP=['fade','up','down','original_M','response']


def receipt(ready,p,mark,fee,d):
    z=ready.copy().reset_index(drop=True)
    k=((z.t.values-START)//MIN).astype(int)
    u=((z.u.values-START)//MIN).astype(int)
    s=z.side.values
    assert (u==k+z.wait+1).all()
    at=u+d
    end=at+30
    active=np.r_[p[:,5]>0,np.zeros(36,bool)]
    op,hi,lo,c=cents(p[:,1:5]).T
    op,hi,lo=[np.r_[v,np.zeros(36,dtype=np.int64)] for v in [op,hi,lo]]
    earlier=k+2
    old_end=k+32
    ok=active[at]&active[end]
    x,y=op[at],op[end]
    z['delay']=d
    z['month']=pd.to_datetime(z.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    z['entry']=np.where(active[at],x,0)
    z['end']=np.where(active[end],y,0)
    z['ok']=ok
    z['right']=ok&(s*(y-x)>0)
    z['flat']=ok&(y==x)
    z['fade']=ok&(s*(y-x)<0)
    z['up']=ok&(y>x)
    z['down']=ok&(y<x)
    z['original_M']=ok&(z.prior.values*(y-x)>0)
    z['response']=np.where(z.outside==1,z.right,z.fade)
    z['old_ok']=active[earlier]&active[old_end]
    z['old_hit']=z.old_ok&(s*(op[old_end]-op[earlier])>0)
    z['first_leg']=active[at]&active[earlier]&(s*(x-op[earlier])>0)
    z['room']=active[at]&active[old_end]&(at<old_end)
    z['rest']=z.room&(s*(op[old_end]-x)>0)
    z['old_room_hit']=z.room&z.old_hit
    z['first_leg_bp']=np.where(active[at]&active[earlier],
                               1e4*s*(x-op[earlier])/op[earlier],np.nan)
    z['old_bp']=np.where(z.old_ok,1e4*s*(op[old_end]-op[earlier])/op[earlier],np.nan)
    z['rest_bp']=np.where(z.room,1e4*s*(op[old_end]-x)/np.maximum(x,1),np.nan)
    z['gross']=np.where(ok,1e4*s*(y-x)/np.maximum(x,1),np.nan)
    ts=fee[1:,0]
    cost=np.r_[fee[1:,1]*mark[479:-1:480,1],0.]
    start=np.searchsorted(ts,z.u+d*MIN,side='right')
    finish=np.searchsorted(ts,z.u+(d+30)*MIN,side='right')
    z['funded']=finish-start
    z['fund_bp']=np.where(start!=finish,1e6*s*cost[start]/np.maximum(x,1),0.)
    z['net']=z.gross-z.fund_bp-7*(1+y/np.maximum(x,1))
    z['stress']=z.gross-z.fund_bp-15*(1+y/np.maximum(x,1))
    j=at[:,None]+np.arange(30)
    pre=u[:,None]+np.arange(d)
    prior=path(c[u-1],hi[pre],lo[pre])[0]
    minutes,side=path(x,hi[j],lo[j])
    z['lead']=z.right&active[j].all(1)&active[pre].all(1)&(prior<0)&(minutes>=5)&(side==s)
    return z


def describe(a,nm):
    totals=['right','old_hit','first_leg','room','old_room_hit','rest','flat','lead','funded']+COMP
    avg=['old_bp','first_leg_bp','rest_bp','gross','net','stress']
    return dict(n=len(a),monthly=len(a)/nm,accuracy=ratio(a.right.sum(),len(a)),missing=(~a.ok).sum(),
                net_n=a.net.count(),**{x:int(a[x].sum()) for x in totals},
                **{x:a[x].mean() for x in avg})


def contrast(a,months,draw):
    tables=a.groupby('month')[['right','old_hit']+COMP].sum().reindex(months,fill_value=0)
    counts=a.groupby('month').size().reindex(months,fill_value=0)
    def delta(arr):
        base=arr[:,0]
        return np.stack([base-arr[:,1],base-arr[:,2:].max(1)],axis=1)
    n=draw@counts.values
    x=delta(draw@tables.values)[n>0]/n[n>0,None]
    p=delta(tables.sum().values[None,:])[0]/len(a)
    lo,hi=np.quantile(x,[.0125,.9875],axis=0)
    return dict(n=len(a),delta_old=p[0],old_low=lo[0],old_high=hi[0],
                delta_best=p[1],best_low=lo[1],best_high=hi[1])


def grade(panels,waves,out):
    scores,ci,losses,cover,monthly=[],[],[],[],[]
    for span,months in SPANS.items():
        n=len(months)
        rng=np.random.default_rng(261228)
        ids=rng.integers(n,size=(10000,n))
        draw=np.array([np.bincount(i,minlength=n) for i in ids])
        for delay,a in panels.items():
            for rule in ('C','C60','All60'):
                z=a[(a[rule]==1)&a.month.isin(months)].sort_values('u')
                for side in [0,1,-1]:
                    group=z if not side else z[z.side==side]
                    keys=dict(rule=rule,delay=delay,span=span,side=side)
                    scores.append({**keys,**describe(group,n)})
                    if rule=='C':
                        ci.append({**keys,**contrast(group,months,draw)})
                if span=='full':
                    for cov in covering(z[['u','side']].rename(columns={'u':'t'}),waves,delay):
                        cover.append(dict(rule=rule,delay=delay,**cov))
                    if delay==2:
                        for m in MONTHS:
                            monthly.append(dict(rule=rule,month=m,**describe(z[z.month==m],1)))
            if span=='full':
                for (watch,status),x in a.groupby(['watch','All60']):
                    losses.append(dict(delay=delay,watch=watch,All60=status,**describe(x,36)))
    out.mkdir(exist_ok=False)
    pd.concat(panels.values()).to_csv(out/'ledger.csv.gz',index=False,compression=PACK)
    for key,items in [('summary',scores),('controls',ci),('losses',losses),('waves',cover),('monthly',monthly)]:
        pd.DataFrame(items).to_csv(out/(key+'.csv'),index=False,float_format='%.12g')
    print(pd.DataFrame(scores).query("span=='full' and side==0 and delay==2")[
        ['rule','n','right','old_hit','first_leg','room','rest','response','net']].to_string(index=False))


if __name__=='__main__':
    assert __debug__
    m=pd.read_csv(ROOT/'confirms.csv.gz')
    ready=m[m.state=='ready']
    data=[read(Path(sys.argv[1])/'raw',tag) for tag in ('perp','mark','fee')]
    panels={d:receipt(ready,*data,d) for d in (1,2,5)}
    grade(panels,pd.read_csv(ROOT/'observed/waves.csv'),Path(sys.argv[2]))
