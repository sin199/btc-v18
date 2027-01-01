"""Directional repair experiment. No endpoint table dependency."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
V23 = HERE.parents[1]
sys.path.insert(0,str(V23/'d6'))
import local
from core import archive, TRAIN, CAL, END, STEP
from train_d6 import RIDGE, targets, _scores

KEY = ['period','venue','h','t']


def design(b):
    c,v = b.close,b.volume
    hour = c.diff(12)
    axis = np.sign(hour)
    r = 1e4*c.pct_change()
    limit = ((b.high-b.low)/c).rolling(12).mean()*1e4
    limit = (np.floor(limit*10+.5)/10).clip(15,45)
    strong = (hour.abs()/c.shift(12)*1e4+1e-8>=limit*2)&(hour*c.diff(3)>0)
    day = r.pow(2).rolling(288).mean().pow(.5).clip(lower=1)
    normal = v.rolling(288).mean()
    data = {'sigma':np.log(day),'risk':np.log(r.abs().rolling(12).mean().clip(lower=.1)/day)}
    for k in (1,3,6,12,48):
        hi,lo = b.high.rolling(k).max(),b.low.rolling(k).min()
        data[f'move{k}'] = axis*(c/c.shift(k)-1)*1e4/day/np.sqrt(k)
        data[f'path{k}'] = axis*c.diff(k)/c.diff().abs().rolling(k).sum().clip(lower=.01)
        data[f'level{k}'] = axis*(2*c-hi-lo)/(hi-lo).clip(lower=.01)
        data[f'volume{k}'] = np.log(v.rolling(k).mean()/normal)
    return strong,axis,pd.DataFrame(data)


def dedup(x,c,h):
    # Same objective as L1, retain eff12 only from the three identical columns.
    for j in (22,23):
        np.testing.assert_array_equal(x[12:,20],x[12:,j])
    x = np.delete(x,[22,23],axis=1)
    i,y = targets(c,h)
    r = np.sqrt((x[i]**2).mean(axis=0))
    r[r==0]=1.
    u = x[i]/r
    w = np.linalg.solve(u.T@u/len(u)+RIDGE*np.eye(len(r)),u.T@y/len(u))/r
    return np.round(w,12)


def train(f,axis,strong,c,h):
    assert len(f)==len(axis)==len(strong)==len(c)==TRAIN
    end = (1+h//5)
    delta = (c.shift(-end)/c.shift(-1)-1)*1e4
    use = (strong & (np.arange(TRAIN)>=288) & (np.arange(TRAIN)+end+12<TRAIN)
           & (delta.abs()>14))
    x = f[use].to_numpy()
    y = (axis[use]*delta[use]>0).to_numpy()
    center=x.mean(axis=0)
    scale=x.std(axis=0).clip(min=1e-6)
    m = LogisticRegression(C=.001,class_weight='balanced',tol=1e-10,max_iter=500)
    m.fit(((x-center)/scale).clip(-5,5),y)
    return dict(names=list(f),center=center.tolist(),scale=scale.tolist(),
                coef=m.coef_[0].tolist(),bias=float(m.intercept_[0]),
                n=len(y),follow=int(y.sum()),last_label=int(np.flatnonzero(use)[-1]+end))


def score(cfg,x):
    assert cfg['names']==list(x)
    y = ((x.to_numpy()-cfg['center'])/cfg['scale']).clip(-5,5)
    return y@cfg['coef']+cfg['bias']


def lock(out):
    out.mkdir(exist_ok=False)
    intervals = [pd.read_csv(V23/'t9'/name,usecols=KEY+['w'])
                 for name in ('early.csv.gz','locked.csv.gz')]
    ref = pd.concat(intervals)
    result,cfg = [],{}
    for v in ('bn','okx'):
        b = archive(v,END)
        x = local.features(b)
        strong,axis,f = design(b)
        for h in (30,45,60):
            model = train(f.iloc[:TRAIN],axis.iloc[:TRAIN],strong.iloc[:TRAIN],b.close.iloc[:TRAIN],h)
            cfg[f'{v}-{h}']=model
            for period,n in [('early',TRAIN),('90d',CAL)]:
                g = ref[(ref.period==period)&(ref.venue==v)&(ref.h==h)].copy().sort_values('t')
                idx = np.searchsorted(b.t,g.t)
                assert len(g)==(17255 if n==TRAIN else 25896)
                np.testing.assert_array_equal(b.t.to_numpy()[idx],g.t)
                assert idx[0]-n>=12 and idx[0]-model['last_label']>12
                original = local.fit(b.iloc[:n],v)
                a = dedup(x[:n],b.close.to_numpy()[:n],h)
                cfg[f'A-{v}-{h}-{period}']=a.tolist()
                g['L'] = np.sign(_scores(x[idx],np.array(original['coef']))[:,(h-30)//15]).astype(int)
                g['A'] = np.sign(_scores(np.delete(x[idx],[22,23],axis=1),a[None,:])[:,0]).astype(int)
                g['strong'] = strong.to_numpy()[idx].astype(int)
                g['axis'] = axis.to_numpy()[idx].astype(int)
                g['z'] = score(model,f.iloc[idx])
                assert np.isfinite(g.z).all() and ((g.w==0)|(g.w==g.L)).all()
                use = g.strong.eq(1)&g.w.ne(0)&g.z.ne(0)
                g['C'] = g.w.where(~use,g.axis*np.sign(g.z)).astype(int)
                assert g.w.ne(0).equals(g.C.ne(0))
                result.append(g)
    (out/'coefficients.json').write_text(json.dumps(cfg,sort_keys=True,allow_nan=False)+'\n')
    pd.concat(result).to_csv(out/'decisions.csv.gz',index=False,float_format='%.12f',
                             compression=dict(method='gzip',mtime=0))


if __name__=='__main__':
    lock(Path(sys.argv[1]))
