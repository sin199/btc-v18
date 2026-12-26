"""Independent reconstruction. Does not call either feature, label, ranking or model builder."""
import json
from math import erf, sqrt, pi
from pathlib import Path
import sys

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
import pandas as pd
from scipy.special import expit

from check_inputs import series, utc, M, ROOT

BASE=utc('2021-11-01')
START=utc('2023-12-01')
DAY=1440*M


def candidates(p):
    """Explicit trailing arrays, excluding the current bar. No pandas rolling."""
    h,l,c=[np.rint(p[:,col]*100).astype('int64') for col in [2,3,4]]
    spans=lambda v: sliding_window_view(v[:-1],240)
    u,v=spans(h),spans(l)
    hi,lo=u[:,:225].max(1),v[:,:225].min(1)
    ok=spans(p[:,5]>0).all(1)&(hi*200>=lo*201)
    ok &= (u[:,225:].max(1)<hi)&(v[:,225:].min(1)>lo)
    x=c[239:-1]
    close_high=(u[:,-1]*10000>=hi*9985)&(u[:,225:-1].max(1)*10000<hi*9985)
    close_low=(v[:,-1]*10000<=lo*10015)&(v[:,225:-1].min(1)*10000>lo*10015)
    hit_hi=close_high&(x*10000<=hi*9995)&(x*10000>=hi*9980)
    hit_lo=close_low&(x*10000>=lo*10005)&(x*10000<=lo*10020)
    j=np.flatnonzero(ok&(hit_hi|hit_lo))
    return pd.DataFrame(dict(t=BASE+(j+240)*M,i=j+240,H=hi[j],L=lo[j],a=np.where(hit_hi[j],1,-1),close=x[j]))


def values(r,p,s,q,basis,lag):
    k=r.i
    a=r.a
    c=r.close/100
    bound=(r.H if a>0 else r.L)/100
    h,l=p[k-1,2:4]
    width=(r.H/r.L-1)*10000
    gap=abs(bound-c)*10000/bound
    f=dict(a=a,width=width,gap=gap,signed_gap=a*gap,signed_width=a*width,
           position=(r.close-r.L)/(r.H-r.L),wick_gap=abs(bound-(h if a>0 else l))*10000/bound,
           body=1e4*(c/p[k-1,1]-1),bar=1e4*(h/l-1))
    for w in (1,5,15,60):
        f['r'+str(w)]=(c/p[k-w-1,4]-1)*10000
    for w in (15,60):
        prev=p[k-1-w:k,4]
        f['vol'+str(w)]=1e4*np.mean(abs(np.diff(prev))/prev[:-1])
    f['signed_vol']=a*f['vol15']
    if not np.all(s[k-60:k,5]>0):
        return f
    for name,arr in [('p',p),('s',s)]:
        for w in [5,15,60]:
            z=arr[k-w:k]
            f[name+'_net'+str(w)]=(2*z[:,7].sum()-z[:,5].sum())/z[:,5].sum()
        v=arr[k-15:k,5].sum()
        f[name+'_vwap']=1e4*(arr[k-1,4]/(arr[k-15:k,6].sum()/v)-1)
        f[name+'_rvol']=arr[k-5:k,5].mean()/arr[k-60:k,5].mean()
    f['basis']=1e4*(c/s[k-1,4]-1)
    f['basis_delta']=f['basis']-1e4*(p[k-16,4]/s[k-16,4]-1)
    slot=((r.t-lag*M)//(5*M)*5*M-BASE)//(5*M)
    assert lag*M<=r.t-(BASE+slot*5*M)<(lag+5)*M
    curr,d30,d120=q[[slot,slot-6,slot-24]]
    if not np.isfinite([curr,d30,d120]).all() or not np.isfinite(basis[k-60:k]).all():
        return f
    for w in [5,60]:
        f['premium'+str(w)]=np.mean(basis[k-w:k])*10000
    f['premium_change']=f['premium5']-f['premium60']
    f['account']=np.log(curr[1])
    for suffix,old in [('30',d30),('120',d120)]:
        f['oi'+suffix],f['crowd'+suffix]=np.log(curr/old)
        f['side_oi'+suffix]=a*f['oi'+suffix]
    f['premium_oi']=f['premium5']*f['oi30']
    f['return_oi']=f['r15']*f['oi30']
    return f


def labels(train,p):
    answers=[]
    for e in train.itertuples():
        k=e.i
        active=p[k:k+36,5]>0
        d=[np.sign(p[k+30+j,1]-p[k+j,1]) for j in (2,5)]
        first=next((j for j in range(32) if (round(p[k+j,2]*100)>=e.H if e.a==1
                                            else round(p[k+j,3]*100)<=e.L)),None)
        answers.append(dict(both=all(active[j] for j in (2,5,32,35)),up=min(d)>0,down=max(d)<0,
                            path=active[:33].all(),D=d[0]==e.a,C=d[0]==e.a and first is not None and first>=7))
    return pd.DataFrame(answers)


def normalized(features,rec):
    raw=features[rec['variables']].values
    return (np.clip(raw,rec['lo'],rec['hi'])-rec['mean'])/rec['sd']


def check_fit(train,fx,p,model,extra):
    y=labels(train,p)
    errors={}
    for name,rec in list(model.items())+list(extra.items()):
        primary=name in model
        ok=y.both if primary else (y.path&(train.a==int(name[1:])))
        ok=ok&fx[rec['variables']].notna().all(1)
        raw=fx.loc[ok,rec['variables']]
        assert len(raw)==rec['rows']
        low=raw.quantile(.005)
        high=raw.quantile(.995)
        clipped=raw.clip(low,high,axis=1)
        st=clipped.std(ddof=0).replace(0.,1.)
        for key,value in [('lo',low),('hi',high),('mean',clipped.mean()),('sd',st)]:
            np.testing.assert_allclose(rec[key],value,rtol=1e-7,atol=1e-8,err_msg=name+'/'+key)
        z=normalized(raw,rec)
        for target in (['up','down'] if primary else ['D','C']):
            answer=y.loc[ok,target].values.astype(int)
            co=rec[target]
            assert int(answer.sum())==co['hits']
            r=expit(z@co['w']+co['b'])-answer
            gradient=np.r_[np.sum(r),z.T@r+10*np.array(co['w'])]/len(r)
            errors[name+'_'+target]=float(np.max(abs(gradient)))
            assert errors[name+'_'+target]<1e-5
    return errors


def check_schedule(b,key,score,side,threshold):
    t=b.t.values
    right=np.maximum(0,np.searchsorted(t,t-180*DAY))
    last=START-60*M
    for j in range(len(t)):
        zone=slice(right[j],j)
        history=score[zone][side[zone]==side[j]]
        n=len(history)
        ge=int((history>=score[j]).sum())
        if key not in ('rare','all'):
            assert side[j] and b[key+'_n'].iat[j]==n and b[key+'_ge'].iat[j]==ge
        action=0
        if t[j]>=START and (threshold==0 or (n>=80 and ge<threshold)):
            action=1 if t[j]-last>=60*M else -1
            if action==1:
                last=t[j]
        assert b[key].iat[j]==action,(key,j,t[j],action)
    return int((b[key]==1).sum())


def audit(cache,grids):
    p,s=[series(cache/'raw',k) for k in ['perp','spot']]
    q,prem=[np.load(grids/(k+'.npy'),allow_pickle=False) for k in ['positions','premium']]
    a=candidates(p)
    rows=lambda keep: a[keep].reset_index(drop=True)
    tr=rows((a.t>=utc('2022-01-01'))&(a.t<utc('2023-05-31')-36*M))
    x=rows(((a.t>=utc('2023-06-01'))&(a.t<utc('2023-11-30')))|
           ((a.t>=START)&(a.t<utc('2026-12-01')-36*M)))
    b,c=[pd.read_csv(ROOT/file,float_precision='round_trip') for file in ('calls.csv.gz','cross-calls.csv.gz')]
    assert x.equals(b[list(x)]) and x[['t','a']].equals(c[['t','a']])
    model,extra=[json.loads((ROOT/file).read_text()) for file in ('models.json','cross-models.json')]
    def compute(z,lag):
        return pd.DataFrame([values(r,p,s,q,prem,lag) for r in z.itertuples()])
    errors=check_fit(tr,compute(tr,10),p,model,extra)
    f=compute(x,10)
    f30=compute(x,30)
    count={}
    for label in ['P','F','M','M30']:
        data=f30 if label=='M30' else f
        level=label[0]
        scores=np.zeros((len(data),2))
        source=np.full(len(data),'',dtype='U3')
        for k in ('P','F','M'):
            z=normalized(data,model[k])
            active=np.isfinite(z).all(1)
            source[active]=label if k==level else k
            for i,sig in enumerate(['up','down']):
                par=model[k][sig]
                scores[active,i]=expit(z[active]@par['w']+par['b'])
            if k==level:
                break
        assert np.array_equal(source,b[label+'_source'].values)
        stored=b[[label+'_up',label+'_down']].values
        np.testing.assert_allclose(scores,stored,rtol=0,atol=5.1e-11)
        side=np.sign(stored[:,0]-stored[:,1])
        np.testing.assert_array_equal(side,b[label+'_side'].values)
        count[label]=check_schedule(b,label,stored.max(1),side,80)
        if label=='M':
            count['rare']=check_schedule(b,'rare',stored.max(1),side,18)
            count['all']=check_schedule(b,'all',stored.max(1),side,0)
    result={}
    for key in ['D','CP','C']:
        pred=np.zeros(len(c))
        source=np.full(len(c),'',dtype='U1')
        for layer in ('P','F','M'):
            for sign in (1,-1):
                co=extra[layer+str(sign)]
                z=normalized(f,co)
                active=np.isfinite(z).all(1)&(x.a==sign)
                source[active]=layer
                entry=co[key[0]]
                pred[active]=expit(z[active]@entry['w']+entry['b'])
            if key=='CP':
                break
        if key=='C':
            np.testing.assert_array_equal(source,c.source.values)
        result[key]=pred
    def passage(g,v):
        if v==0:
            return 0.
        return erf(g/v/sqrt(7*pi))-erf(g/v/sqrt(32*pi))
    result['G']=[passage(g,v) for g,v in zip(f.gap,f.vol15)]
    for key,val in result.items():
        score=c[key+'_score'].values
        np.testing.assert_allclose(val,score,atol=5.2e-11,rtol=0)
        count[key]=check_schedule(c,key,score,x.a.values,80)
    return dict(training=len(tr),reference=int((x.t<START).sum()),test=int((x.t>=START).sum()),
                issued=count,models=len(errors),max_abs_penalized_mean_gradient=round(max(errors.values()),10))


if __name__=='__main__':
    assert __debug__
    r=audit(Path(sys.argv[1]),Path(sys.argv[2]))
    print(r)
    with Path(sys.argv[3]).open('x') as f:
        print(json.dumps(r,indent=2,sort_keys=True),file=f)
