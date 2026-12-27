"""P ranks once at T+60s. J and Q never change P history or its cooldown."""
from pathlib import Path
import json
import warnings
import sys
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.exceptions import ConvergenceWarning

from near.archive import check
from near.predict import project,protect
from near.price.inputs import ROOT,BLOCKS,TEST,END,MIN,DAY,BASE,FULL,csv


def fit(train,fields,start):
    x=train[fields].to_numpy(float)
    t=train.t.to_numpy()
    stop=t[-1]+37*MIN
    check(stop<=start-DAY and np.all(np.diff(t)>0) and np.isfinite(x).all(),'temporal separation')
    mu=x.mean(0)
    sd=x.std(0)
    sd[sd==0]=1
    pars=[]
    for label in ('up','down'):
        with warnings.catch_warnings():
            warnings.simplefilter('error',ConvergenceWarning)
            r=LogisticRegression(C=.01,solver='newton-cholesky',tol=1e-11,max_iter=200)
            r.fit((x-mu)/sd,train[label].to_numpy())
        pars.append((r.coef_[0].tolist(),float(r.intercept_[0])))
    return dict(columns=fields,coef=[p[0] for p in pars],intercept=[p[1] for p in pars],
                mean=mu.tolist(),scale=sd.tolist(),train_start=int(t[0]),
                last_label_close=int(stop-1),rows=len(train))


def forecast(inputs,labels,start,end):
    old=labels.loc[labels.block==start,['t','up','down']]
    check(old.t.is_unique and (old.t+37*MIN<=start-DAY).all(),'training only')
    train=old.merge(inputs,on='t',how='left',validate='1:1')
    check((train.before&train.later&train.quiet).eq(1).all(),'training data')
    models=dict(P=fit(train,BASE,start),J=fit(train,FULL,start))
    subset=inputs[(inputs.t>=start-30*DAY)&(inputs.t<end)].copy().reset_index(drop=True)
    obs=subset.quiet.eq(1)&subset.before.eq(1)
    subset['P']=np.where(obs,project(subset,models['P']),0)
    subset['J']=np.where(obs&subset.later.eq(1),project(subset,models['J']),0)
    stamp=subset.t.to_numpy()
    mag=np.abs(subset.P.to_numpy())
    lower=np.searchsorted(stamp,stamp-30*DAY)
    n=np.zeros_like(mag)
    le=np.zeros_like(mag)
    for i in np.flatnonzero((stamp>=start)&(mag>0)):
        past=mag[lower[i]:i]
        n[i]=np.count_nonzero(past)
        le[i]=np.count_nonzero((past>0)&(past<=mag[i]))
    subset['hist']=n
    subset['le']=le
    subset['block']=start
    return subset[stamp>=start],models


def act(t,mask):
    next_at=TEST
    out=np.zeros(len(t),int)
    for i in np.flatnonzero(mask):
        if t[i]<next_at:
            out[i]=-1
        else:
            out[i]=1
            next_at=t[i]+60*MIN
    return out


def decide(f):
    check((np.diff(f.t)>0).all() and f.t.min()>=TEST and f.t.max()+37*MIN<=END,'clock order')
    rank=(f.P!=0)&(f['hist']>=400)&(f.le_count*50>=49*f['hist'])
    agree=(f.J!=0)&(np.sign(f.P)==np.sign(f.J))
    f['P_act']=act(f.t.to_numpy(),rank.to_numpy())
    f['Q_act']=act(f.t.to_numpy(),(rank&agree&f.untouched.eq(1)).to_numpy())
    f['Q_reason']=np.select([f.before.eq(0),f.quiet.eq(0),f.P.eq(0),f['hist']<400,~rank,
                           f.later.eq(0),f.J.eq(0),~agree,f.untouched.eq(0),f.Q_act.eq(-1)],
                           ['unavailable','active','zero','history','rank','late_data','late_zero',
                            'disagree','touched','cooldown'],default='sent')
    f['renew']=np.where(f.J==0,np.sign(f.P),np.sign(f.J)).astype(int)
    check(f.Q_act.eq(1).equals(f.Q_reason.eq('sent')),'reasons')
    return f


def run(out):
    protect('PRICE_PLAN','PRICE_INPUTS')
    out.mkdir()
    d=pd.read_csv(ROOT/'inputs/rows.csv.gz',float_precision='round_trip')
    train=pd.read_csv(ROOT/'inputs/train.csv.gz')
    weights={}
    blocks=[]
    for start,end in zip(BLOCKS[:-1],BLOCKS[1:],strict=True):
        result,models=forecast(d,train,start,end)
        blocks.append(result)
        weights[str(start)]=models
    f=decide(pd.concat(blocks,ignore_index=True).rename(columns={'le':'le_count'}))
    check(np.array_equal(f.t,np.arange(TEST+7*MIN,END-37*MIN+1,15*MIN)),'omitted grid')
    table=f[['t','block','prior_close','quiet','before','later','untouched','P','J','renew','hist',
             'le_count','P_act','Q_act','Q_reason']].copy()
    for k in ('move15','move1'):
        table[k]=np.sign(f[k]).astype(int)
    chosen=table[(table.P_act==1)|(table.Q_act==1)]
    for tag in ('P','Q'):
        idx=chosen.loc[chosen[tag+'_act']==1,'t']
        check((np.diff(idx)>=60*MIN).all(),'cooldown')
    csv(table,out/'actions.csv.gz')
    csv(chosen,out/'selected.csv')
    (out/'coefficients.json').write_text(json.dumps(weights,indent=2,sort_keys=True,allow_nan=False)+'\n')
    print('grid',len(table),'union',len(chosen),'P',sum(f.P_act==1),'Q',sum(f.Q_act==1),
          'changed',sum((f.P_act==1)&(np.sign(f.P)!=f.renew)))


if __name__=='__main__':
    run(Path(sys.argv[1]))
