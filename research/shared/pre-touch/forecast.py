"""Select approaches using only complete bars. Fit, then freeze before outcome evaluation."""
from bisect import bisect_left, insort
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from market import MIN, START, STOP, ROOT, read, utc
from prepare import BEGIN, HISTORY, TEST, DAY, load_grids

END_FIT=utc('2023-05-31')
END_HISTORY=utc('2023-11-30')
PACK={'method':'gzip','compresslevel':7,'mtime':0}
METHODS=['P','F','M','M30']
RULES=['P','F','M','M30','rare','all']


def cents(p):
    a=p*100
    assert np.max(np.abs(np.rint(a)-a))<1e-4
    return np.rint(a).astype(np.int64)


def approaches(p):
    """Index i is the first bar we cannot use, with i=0 at START."""
    o,h,l,c=cents(p[:,1:5]).T
    ok=(p[:,5]>0).astype(int)
    active=np.r_[0,np.cumsum(ok)]
    # At i-16 inclusive, the preceding 225 bars are i-240 ... i-16.
    i=np.arange(240,len(p))
    valid=active[i]-active[i-240]==240
    def ext(price,w,method,at):
        rolling=pd.Series(price).rolling(w)
        return getattr(rolling,method)().values[at].astype(np.int64)
    H=ext(h,225,'max',i-16)
    L=ext(l,225,'min',i-16)
    valid &= (H-L)*10000 >= 50*L
    last_hi=ext(h,14,'max',i-2)
    last_lo=ext(l,14,'min',i-2)
    valid &= (np.maximum(last_hi,h[i-1])<H)&(np.minimum(last_lo,l[i-1])>L)
    U=(H-c[i-1])*10000
    D=(c[i-1]-L)*10000
    upper=((H-last_hi)*10000>15*H)&((H-h[i-1])*10000<=15*H)&(U>=5*H)&(U<=20*H)
    lower=((last_lo-L)*10000>15*L)&((l[i-1]-L)*10000<=15*L)&(D>=5*L)&(D<=20*L)
    assert not (valid&upper&lower).any()
    take=valid&(upper|lower)
    return pd.DataFrame(dict(i=i[take],t=START+i[take]*MIN,a=np.where(upper[take],1,-1),
                             H=H[take],L=L[take],close=c[i[take]-1]))


def features(events,p,s,positions,premium):
    k=events.i.to_numpy()
    a,H,L,c=[events[col].to_numpy() for col in ['a','H','L','close']]
    bound=np.where(a==1,H,L)
    wick=np.where(a==1,p[k-1,2],p[k-1,3])
    gap=(bound-c)*a*10000/bound
    width=(H-L)*10000/L
    ret={w:1e4*(p[k-1,4]/p[k-1-w,4]-1) for w in [1,5,15,60]}
    P={'a':a,'width':width,'gap':gap,'wick_gap':a*1e4*(1-100*wick/bound),
       'position':(c-L)/(H-L),'body':1e4*(p[k-1,4]/p[k-1,1]-1),
       'bar':1e4*(p[k-1,2]/p[k-1,3]-1),'signed_width':a*width,'signed_gap':a*gap}
    for w,r in ret.items():
        P['r'+str(w)]=r
    def window(w):
        return k[:,None]+np.arange(-w,0)
    for w in (15,60):
        ix=window(w)
        P['vol'+str(w)]=1e4*np.abs(p[ix,4]/p[ix-1,4]-1).mean(1)
    P['signed_vol']=a*P['vol15']
    assert np.isfinite(np.array(list(P.values()))).all()
    F=P.copy()
    for tag,z in [('p',p),('s',s)]:
        vol={}
        for w in (5,15,60):
            j=window(w)
            v=vol[w]=z[j,5].sum(1)
            F[tag+'_net'+str(w)]=2*z[j,7].sum(1)/np.where(v>0,v,np.nan)-1
        F[tag+'_rvol']=12*vol[5]/np.where(vol[60]>0,vol[60],np.nan)
        q=z[window(15),6].sum(1)
        F[tag+'_vwap']=1e4*(z[k-1,4]*vol[15]/np.where(q>0,q,np.nan)-1)
    for w in (0,15):
        ix=k-1-w
        basis=1e4*(p[ix,4]/s[ix,4]-1)
        if w==0:
            F['basis']=basis
        else:
            F['basis_delta']=F['basis']-basis
    F['basis']=np.where(np.all(s[window(60),5]>0,axis=1),F['basis'],np.nan)
    result={'P':pd.DataFrame(P),'F':pd.DataFrame(F)}
    for lag,label in ((10,'M'),(30,'M30')):
        idx=(k-lag)//5
        block=positions[idx[:,None]-np.array([0,6,24])]
        oi,ratio=np.log(block[:,:,0]),np.log(block[:,:,1])
        M=F.copy()
        M['premium5']=1e4*premium[window(5)].mean(1)
        M['premium60']=1e4*premium[window(60)].mean(1)
        M['premium_change']=M['premium5']-M['premium60']
        M['account']=ratio[:,0]
        for j,w in enumerate(('30','120'),1):
            M['oi'+w]=oi[:,0]-oi[:,j]
            M['crowd'+w]=ratio[:,0]-ratio[:,j]
            M['side_oi'+w]=a*M['oi'+w]
        M['return_oi']=ret[15]*M['oi30']
        M['premium_oi']=M['premium5']*M['oi30']
        result[label]=pd.DataFrame(M)
    return result


def fit_one(data,labels):
    eligible=np.isfinite(data.values).all(1)&np.isfinite(labels).all(1)
    x=data.values[eligible]
    lo,hi=np.quantile(x,[.005,.995],axis=0)
    cap=np.clip(x,lo,hi)
    mu=cap.mean(0)
    sd=cap.std(0)
    sd[sd==0]=1
    z=(cap-mu)/sd
    model={'variables':data.columns.tolist(),'lo':lo.tolist(),'hi':hi.tolist(),
           'mean':mu.tolist(),'sd':sd.tolist(),'rows':int(eligible.sum())}
    for key,side in [('up',1),('down',-1)]:
        y=(side*labels[eligible]>0).all(1)
        lr=LogisticRegression(C=.1,solver='lbfgs',tol=1e-10,max_iter=1200).fit(z,y)
        model[key]={'w':lr.coef_[0].tolist(),'b':float(lr.intercept_[0]),'hits':int(y.sum())}
    return model


def predict(data,model):
    assert model['variables']==data.columns.tolist()
    x=data.values
    mask=np.isfinite(x).all(1)
    z=(np.clip(x[mask],model['lo'],model['hi'])-model['mean'])/model['sd']
    scores=np.full((len(x),2),np.nan)
    for j,key in enumerate(['up','down']):
        co=model[key]
        scores[mask,j]=np.round(1/(1+np.exp(-(z@co['w']+co['b']))),10)
    return mask,scores


def ranks(times,sides,scores):
    """Only observations strictly before t enter its reference set. Ties count against issuance."""
    n=np.zeros(len(times),dtype=int)
    ge=np.zeros_like(n)
    for a in [1,-1]:
        ordered=[]
        subset=np.flatnonzero(sides==a)
        left=0
        for j in subset:
            while times[subset[left]]<times[j]-180*DAY:
                old=scores[subset[left]]
                pos=bisect_left(ordered,old)
                assert ordered[pos]==old
                ordered.pop(pos)
                left+=1
            n[j]=len(ordered)
            ge[j]=n[j]-bisect_left(ordered,scores[j])
            insort(ordered,scores[j])
    return n,ge


def schedule(t,qualified):
    keep=np.zeros(len(t),dtype=np.int8)
    free=TEST
    for j in np.flatnonzero(qualified & (t>=TEST)):
        if t[j]>=free:
            keep[j]=1
            free=t[j]+60*MIN
        else:
            keep[j]=-1
    return keep


def lock(events,inputs,models):
    b=events.copy()
    t=b.t.to_numpy()
    for label in METHODS:
        param='M' if label=='M30' else label
        mask,prob=predict(inputs[label],models[param])
        if label!='P':
            prev='P' if label=='F' else 'F'
            prob[~mask]=b.loc[~mask,[prev+'_up',prev+'_down']].values
            b[label+'_source']=np.where(mask,label,b[prev+'_source'].values)
        else:
            assert mask.all()
            b[label+'_source']='P'
        b[label+'_up'],b[label+'_down']=prob.T
        side=np.sign(prob[:,0]-prob[:,1]).astype(int)
        b[label+'_side']=side
        n,ge=ranks(t,side,prob.max(1))
        b[label+'_n'],b[label+'_ge']=n,ge
        b[label]=schedule(t,(n>=80)&(ge<80)&(side!=0))
        if label=='M':
            b['rare']=schedule(t,(n>=80)&(ge<18)&(side!=0))
            b['all']=schedule(t,side!=0)
    return b


def run(action,cache,grid,target):
    assert __debug__
    fit=action=='fit'
    assert fit or action=='lock'
    until=END_FIT if fit else STOP
    p,s=(read(cache/'raw',tag,until) for tag in ('perp','spot'))
    z=approaches(p)
    if fit:
        z=z[(z.t>=BEGIN)&(z.t<END_FIT-36*MIN)]
    else:
        z=z[((z.t>=HISTORY)&(z.t<END_HISTORY))|((z.t>=TEST)&(z.t<STOP-36*MIN))]
    z=z.reset_index(drop=True)
    pos,prem=load_grids(grid)
    data=features(z,p,s,pos[:len(p)//5],prem[:len(p)])
    if fit:
        k=z.i.to_numpy()[:,None]+[2,5]
        assert np.max(k)+30 < len(p)
        labels=np.where((p[k,5]>0)&(p[k+30,5]>0),p[k+30,1]-p[k,1],np.nan)
        models={key:fit_one(data[key],labels) for key in ('P','F','M')}
        with target.open('x') as f:
            json.dump(models,f,indent=2,sort_keys=True)
            f.write('\n')
        print('fit candidates',len(z),'trained',[(k,m['rows']) for k,m in models.items()])
    else:
        models=json.loads((ROOT/'models.json').read_text())
        b=lock(z,data,models)
        b.to_csv(target,index=False,compression=PACK,mode='x')
        y=b[b.t>=TEST]
        print('reference',len(b)-len(y),'test candidates',len(y))
        print('issued', (y[RULES]==1).sum().to_dict())
        print('M data',y.M_source.value_counts().to_dict())


if __name__=='__main__':
    run(sys.argv[1],*map(Path,sys.argv[2:]))
