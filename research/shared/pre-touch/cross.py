"""PT02. Try a directly observable first passage and direction target."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.special import erf, expit
from sklearn.linear_model import LogisticRegression

from forecast import (MIN, ROOT, END_FIT, STOP, TEST, BEGIN, PACK, read, load_grids,
                      approaches, features, ranks, schedule, cents)

RULES=['C','CP','D','G']


def target(b,p):
    k=b.i.values
    k32=k[:,None]+np.arange(33)
    ok=np.all(p[k32,5]>0,axis=1)
    up=cents(p[k32[:,:-1],2])>=b.H.values[:,None]
    down=cents(p[k32[:,:-1],3])<=b.L.values[:,None]
    hit=np.where(b.a.values[:,None]==1,up,down)
    first=np.where(hit.any(1),hit.argmax(1),-1)
    right=b.a.values*(p[k+32,1]-p[k+2,1])>0
    return ok,{'C':right&(first>=7),'D':right}


def fit(b,p,x):
    active,y=target(b,p)
    models={}
    for layer in ['P','F','M']:
        for sign in [-1,1]:
            take=(b.a.values==sign)&active&np.isfinite(x[layer].values).all(1)
            vals=x[layer].values[take]
            lo,hi=np.quantile(vals,[.005,.995],axis=0)
            cap=np.clip(vals,lo,hi)
            mu=cap.mean(0)
            sd=cap.std(0)
            sd[sd==0]=1
            record=dict(lo=lo.tolist(),hi=hi.tolist(),mean=mu.tolist(),sd=sd.tolist(),
                        rows=len(vals),variables=list(x[layer]))
            for label in ['C','D']:
                truth=y[label][take]
                model=LogisticRegression(C=.1,solver='lbfgs',tol=1e-10,max_iter=1200)
                model.fit((cap-mu)/sd,truth)
                record[label]=dict(w=model.coef_[0].tolist(),b=float(model.intercept_[0]),
                                   hits=int(truth.sum()))
            models[layer+str(sign)]=record
    return models


def apply(b,x,models):
    result=b[['t','a']].copy()
    cp=np.full(len(b),np.nan)
    outputs={k:np.full(len(b),np.nan) for k in ['C','D']}
    fallback=np.zeros(len(b),dtype='U1')
    for layer in ['P','F','M']:
        for sign in [-1,1]:
            take=(b.a.values==sign)&np.isfinite(x[layer].values).all(1)
            record=models[layer+str(sign)]
            assert list(x[layer])==record['variables']
            vals=x[layer].values[take]
            z=(np.clip(vals,record['lo'],record['hi'])-record['mean'])/record['sd']
            for key in ['C','D']:
                par=record[key]
                outputs[key][take]=expit(z@par['w']+par['b'])
            fallback[take]=layer
        if layer=='P':
            cp=outputs['C'].copy()
    outputs['CP']=cp
    g=x['P'].gap.values
    sigma=x['P'].vol15.values*np.sqrt(np.pi/2)
    v=np.divide(g,sigma,out=np.full(len(g),np.inf),where=sigma>0)
    outputs['G']=erf(v/np.sqrt(14))-erf(v/np.sqrt(64))
    result['source']=fallback
    for k in RULES:
        val=np.round(outputs[k],10)
        assert np.isfinite(val).all()
        n,ge=ranks(result.t.values,result.a.values,val)
        result[k+'_score']=val
        result[k+'_n'],result[k+'_ge']=n,ge
        result[k]=schedule(result.t.values,(n>=80)&(ge<80))
    return result


def run(action,cache,grid,target_path):
    assert action in ('fit','lock') and __debug__
    until=END_FIT if action=='fit' else STOP
    p,s=(read(cache/'raw',kind,until) for kind in ('perp','spot'))
    if action=='fit':
        b=approaches(p)
        b=b[(b.t>=BEGIN)&(b.t<END_FIT-36*MIN)].reset_index(drop=True)
    else:
        b=pd.read_csv(ROOT/'calls.csv.gz',usecols=['i','t','a','H','L','close'])
    pos,prem=load_grids(grid)
    x=features(b,p,s,pos[:len(p)//5],prem[:len(p)])
    if action=='fit':
        models=fit(b,p,x)
        with target_path.open('x') as f:
            print(json.dumps(models,sort_keys=True,indent=2),file=f)
        print('training',[(k,m['rows'],m['C']['hits'],m['D']['hits']) for k,m in models.items()])
    else:
        selected=apply(b,x,json.loads((ROOT/'cross-models.json').read_text()))
        selected.to_csv(target_path,mode='x',index=False,compression=PACK)
        print('issued',(selected[RULES]==1).sum().to_dict())
        print('C',selected[selected.C==1].a.value_counts().to_dict())


if __name__=='__main__':
    run(sys.argv[1],*map(Path,sys.argv[2:]))
