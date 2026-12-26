"""One training pass. Only prepared first-90-second inputs and pre-cutoff labels are read."""
import json
from pathlib import Path
import sys
from hashlib import sha256
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from scipy.special import expit
from tape.source import TRAIN_STOP, TEST, STOP

PRICE = ['margin','sign','return90','return30']
FLOW = PRICE+['imbalance60','imbalance30']


def features(f):
    ready=f.ready.eq(1).values
    z=pd.DataFrame({'margin':f.G*1e-8,'sign':np.sign(f.G)})
    for name,start in [('return90',f.previous),('return30',f.close60)]:
        z[name]=np.where(ready,(f.close90-start)*10_000/np.maximum(start,1),0.)
    for n in ('60','30'):
        buy=f['buy'+n]
        sell=f['sell'+n]
        assert np.all((buy+sell>0)==ready)
        z['imbalance'+n]=(buy-sell)/np.maximum(buy+sell,1)
    assert np.isfinite(z.values).all()
    return z


def logistic(x,indices,y,valid):
    train=x[indices]
    avg=train.mean(axis=0)
    sd=train.std(axis=0)
    sd[sd==0]=1.
    z=(x-avg)/sd
    models=[]
    for side in y.T:
        assert np.min(side)==0 and np.max(side)==1
        solver=LogisticRegression(solver='lbfgs',C=0.1,tol=1e-11,max_iter=1500)
        solver.fit(z[indices],side)
        models.append(np.r_[solver.intercept_[0],solver.coef_[0]])
    beta=np.vstack(models)
    p=expit(z@beta[:,1:].T+beta[:,0])
    difference=np.rint((p[:,0]-p[:,1])*1e8).astype('int64')
    return np.where(valid,difference,0),dict(mean=avg.tolist(),sd=sd.tolist(),coef=beta.tolist())


def compute(f,labels):
    assert f.t.is_unique and f.t.is_monotonic_increasing
    assert labels.t.is_unique and labels.t.is_monotonic_increasing
    assert labels.ms2130.max()<TRAIN_STOP and labels.t.max()<TRAIN_STOP<TEST
    assert (labels.t+2_140_000<=TRAIN_STOP).all()
    z=features(f)
    indices=np.searchsorted(f.t.values,labels.t.values)
    assert np.array_equal(f.t.values[indices],labels.t.values)
    for d in [150,330,1950,2130]:
        wait=labels[f'ms{d}']-labels.t-d*1000
        assert wait.between(0,9999).all() and (labels[f'p{d}']>0).all()
    for col,side in [('up',1),('down',-1)]:
        both=((labels.p1950-labels.p150)*side>0)&((labels.p2130-labels.p330)*side>0)
        np.testing.assert_array_equal(labels[col],both.astype(int))
    assert f.ready.iloc[indices].eq(1).all()
    y=labels[['up','down']].values
    assert np.isin(y,[0,1]).all() and (y.sum(axis=1)<=1).all()
    info=dict(training=len(labels),training_sha256=sha256(labels.to_csv(index=False).encode()).hexdigest(),
              first=int(labels.t.min()),last=int(labels.t.max()),last_price=int(labels.ms2130.max()),
              last_exclusive=TRAIN_STOP,first_test=TEST,end_test_exclusive=STOP,
              up=int(y[:,0].sum()),down=int(y[:,1].sum()))
    pred=f[['t','G','screen','direction','ready']].copy()
    for key,cols in [('C',PRICE),('F',FLOW)]:
        pred[key],w=logistic(z[cols].values,indices,y,f.ready.eq(1).values)
        info[key]=dict(columns=cols,**w)
    pred['follow']=np.sign(z.return90).astype(int)
    pred['fade']=-pred.follow
    pred['up']=1
    pred['down']=-1
    pred=pred.loc[(pred.t>=TEST)&(pred.t<STOP)]
    assert len(pred)==665
    return pred,info


def run(inputs,out):
    f=pd.read_csv(inputs/'inputs.csv')
    labels=pd.read_csv(inputs/'train.csv')
    pred,info=compute(f,labels)
    out.mkdir()
    pred.to_csv(out/'calls.csv',index=False)
    (out/'weights.json').write_text(json.dumps(info,allow_nan=False,sort_keys=True,indent=2)+'\n')
    print('training rows',info['training'],'new test rows',len(pred),
          'valid',int(pred.ready.sum()),'changed by flow',np.sum(np.sign(pred.C)!=np.sign(pred.F)))


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
