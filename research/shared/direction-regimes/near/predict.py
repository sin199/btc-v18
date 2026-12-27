"""Fit using closed training labels and publish every candidate, not just the selected ones."""
import json
import sys
from pathlib import Path
import warnings

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression

from near.archive import HERE, check, fingerprint, pinned
from near.inputs import csv, MIN, DAY, BEGIN, LIMIT, TEST, END

MODELS=('P','C','N','Y')
WIDE=['i','di','loc']
EXTRA=['extra','dextra','tilt']
PRICE=['move15','flow15','move1','flow1']


def protect(*names):
    for stem in names:
        for line in (HERE/(stem+'.sha256')).read_text().splitlines():
            code,relative = line.split()
            check(fingerprint(HERE/relative)==code,relative)


def columns(core,name):
    out=PRICE+(['G','gs'] if core else [])
    if name!='P':
        out+=WIDE
    if name=='N':
        out+=EXTRA
    if name=='Y':
        out+=['y_'+k for k in EXTRA]
    return out


def train(f, y, fields):
    sample=f[f.valid.eq(1)&(f.t+37*MIN<=LIMIT)]
    check((sample.t>=BEGIN).all() and y.t.tolist()==sample.t.tolist(),'temporal training split')
    x=sample[fields].to_numpy(float)
    targets=y[['up','down']].to_numpy(int)
    check(np.isfinite(x).all() and np.isin(targets,[0,1]).all() and
          (targets.sum(1)<=1).all(),'bad training controls')
    mu=x.mean(0)
    sd=x.std(0)
    sd[sd==0]=1.
    slopes=[]
    offsets=[]
    for j in [0,1]:
        with warnings.catch_warnings():
            warnings.simplefilter('error', ConvergenceWarning)
            fit=LogisticRegression(C=.01,solver='newton-cholesky',tol=1e-11,max_iter=200)
            fit.fit((x-mu)/sd,targets[:,j])
        slopes.append(fit.coef_[0].tolist())
        offsets.append(float(fit.intercept_[0]))
    return dict(columns=fields,rows=len(sample),train_start=int(sample.t.iloc[0]),
                last_label_close=int(sample.t.iloc[-1]+37*MIN-1),positives=targets.sum(0).tolist(),
                mean=mu.tolist(),scale=sd.tolist(),coef=slopes,intercept=offsets)


def project(f,fit):
    x=f[fit['columns']].to_numpy(float)
    weights=np.asarray(fit['coef'])
    raw=x/np.asarray(fit['scale']) @ (weights[0]-weights[1])
    # Missing inputs may not turn into forecasts. Include a zero only as a no-decision marker.
    return np.rint(np.where(np.isfinite(raw),raw,0.)*1.e8).astype(np.int64)


def rankings(t,score,available):
    """Use only prior eligible scores, before applying the alert cooldown."""
    check((np.diff(t)>0).all() and len(t)==len(score)==len(available),'history order')
    mag=np.abs(score)
    use=available&(score!=0)
    lo=np.searchsorted(t,t-30*DAY)
    size=np.zeros(len(t),int)
    le=size.copy()
    for i in np.flatnonzero(use & (t>=TEST)):
        a=mag[lo[i]:i][use[lo[i]:i]]
        size[i]=len(a)
        le[i]=np.count_nonzero(a<=mag[i])
    return size,le


def schedule(t,n,le):
    passed=(t>=TEST)&(n>=400)&(100*le>=98*n)
    eligible=TEST
    flag=np.zeros(len(t),int)
    for i in np.flatnonzero(passed):
        if t[i]<eligible:
            flag[i]=-1
        else:
            flag[i]=1
            eligible=t[i]+60*MIN
    return flag


def fixed(frame):
    focus=frame.t.ge(TEST)&frame.G_act.eq(1)
    d=frame.loc[focus].copy()
    d['A']=0
    d['B']=0
    for phase,prior in [(0,'quality'),(15,'transfer')]:
        hist=pd.read_csv(pinned('spot/'+prior+'/locked/decisions.csv')).set_index('t')
        mask=d.phase==phase
        pick=d.loc[mask,'t']
        check(np.array_equal(hist.loc[pick,'G'],d.loc[mask,'G']), 'legacy G')
        d.loc[mask,['A','B']]=hist.loc[pick,['A','B']].to_numpy()
    for name,allowed in [('two',d.valid==1),('today',d.ok==1),('clean',d.healthy==1)]:
        d[name]=np.where(allowed & d.N.ne(0),np.sign(d.N),np.sign(d.G)).astype(int)
    return d.reset_index(drop=True)


def choose(f,frame):
    t=f.t.to_numpy()
    for key in MODELS+('P_all','healthy_N'):
        if key=='P_all':
            allowed=f.quiet.eq(1)
            score=frame.P.to_numpy()
        elif key=='healthy_N':
            allowed=f.quiet.eq(1)&f.healthy.eq(1)
            score=frame.N.to_numpy()
        else:
            allowed=f.valid.eq(1)
            score=frame[key].to_numpy()
        n,le=rankings(t,score,allowed.to_numpy())
        frame[key+'_n']=n
        frame[key+'_le']=le
        if key!='healthy_N':
            frame[key+'_act']=schedule(t,n,le)
    frame['H']=np.where(f.healthy.eq(1),frame.N,frame.P)
    for v in ('_n','_le'):
        frame['H'+v]=np.where(f.healthy.eq(1),frame['healthy_N'+v],frame['P_all'+v])
    frame['H_act']=schedule(t,frame.H_n.to_numpy(),frame.H_le.to_numpy())
    return frame.loc[frame.t.ge(TEST)].reset_index(drop=True)


def analyze(kind,health):
    iscore=kind=='core'
    f=pd.read_csv(HERE/'inputs'/(kind+'.csv.gz'),float_precision='round_trip')
    y=pd.read_csv(HERE/'inputs'/(kind+'_train.csv.gz'))
    h=pd.read_csv(health/(kind+'.csv.gz'))
    check(f.t.equals(h.t) and (h.healthy<=f.ok).all() and
          f.t.is_monotonic_increasing and f.t.is_unique and (f.t+37*MIN<=END).all(), 'index')
    f=f.merge(h,on='t',validate='1:1')
    check(((f.quiet&f.ok&f.y_ok)==f.valid).all(),'window mask')
    fits={name:train(f,y,columns(iscore,name)) for name in MODELS}
    names=['t','prior_close','quiet','ok','y_ok','valid','stale','outside','healthy']
    d=f[names+(['phase','G','G_act'] if iscore else [])].copy()
    for method in MODELS:
        score=project(f,fits[method])
        ready=f.quiet.eq(1)
        if method in ('C','N','Y'):
            ready=ready&f.ok.eq(1)
        if method=='Y':
            ready=ready&f.y_ok.eq(1)
        d[method]=np.where(ready,score,0)
    for name in ('move1','move15','direct'):
        valid=f.ok.eq(1) if name=='direct' else f.quiet.eq(1)
        d[name]=np.where(valid,np.sign(f[name]),0).astype(int)
    result=fixed(d) if iscore else choose(f,d)
    return result,fits


def main(health,out):
    protect('PLAN','INPUT_EVIDENCE')
    protect('INPUT_AUDIT')
    for kind in ['core','new']:
        suffix=kind+'.csv.gz'
        check(fingerprint(health/suffix)==fingerprint(HERE/'health'/suffix), 'health flags')
    out.mkdir()
    allfits={}
    for key in ('core','new'):
        result,allfits[key]=analyze(key,health)
        csv(result,out/(key+'.csv.gz'))
        if key=='core':
            print('original G denominator, eligible')
            print(result.groupby('phase').valid.agg(['size','sum']))
        else:
            picked=result[[k+'_act' for k in MODELS+('P_all','H')]].eq(1)
            print('shifted-grid decisions',picked.sum().to_dict(),'union',picked.any(axis=1).sum())
            csv(result[picked.any(axis=1)],out/'selected.csv')
    (out/'coefficients.json').write_text(json.dumps(allfits,sort_keys=True,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
