"""Causal 30-day walk forward on a fixed calendar, with independent one-vs-rest heads."""
import argparse
import json
from pathlib import Path

from feed import (PREV, HERE, D, H, END, SIDES, WINDOWS, np, pd, verify, pinned, inputs,
                  bars, minute, usable)
from label import persistent
from model_basis import PRICE, targets
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from scipy.special import expit

Y=(1,-1,0)
REF=['v23','price','hour','long','short']
METHODS=['all','select','fresh',*REF]


def read(p):
    return pd.read_csv(p,float_precision='round_trip')


def calendar():
    calls=read(PREV/'forecasts/calls.csv')
    history=read(PREV/'forecasts/context.csv')
    table=pd.concat([calls,history],ignore_index=True)
    table['j']=table.i+(table.year-2024)*END
    assert not table.duplicated(['year','venue','i']).any()
    return table.sort_values(['venue','year','i'])


def cycles(table):
    for (k,y),group in table.groupby(['venue','year']):
        for w,(lo,hi) in WINDOWS.items():
            if (group.window==w).sum()==0:
                continue
            for local in range(lo,hi,30):
                start=(y-2024)*END+local*D
                x=group.j
                cal=group[(x>=start-60*D)&(x<start-H)]
                test=group[(x>=start)&(x<start+30*D)&(group.window==w)]
                assert len(cal)>=20 and len(test)>0
                yield f'{k}-{y}-{w}-{local}',start,cal,test


def forecast(m,x):
    z=np.clip((x-np.asarray(m['mean']))/np.asarray(m['scale']),-5,5)
    pp=expit(z@np.asarray(m['coef']).T+m['bias'])
    prob=pp[:,:3]/pp[:,:3].sum(1,keepdims=True)
    return prob,pp[:,3:]


def estimate_model(b,ticks,valid,x,start,cal):
    split=start-60*D
    begin=split-215*D
    rows=np.arange(begin,split-H)
    rows=rows[valid[rows]&np.isfinite(x[rows]).all(1)]
    assert rows[-1]+H<split<=cal.j.min() and cal.j.max()+H<start
    target=persistent(ticks[:split*5],rows)[0]
    old=targets(b.iloc[begin:split].reset_index(drop=True))[rows-begin]
    transform=StandardScaler().fit(x[rows])
    z=np.clip(transform.transform(x[rows]),-5,5)
    m=dict(fields=PRICE,first=int(rows[0]),last=int(rows[-1]),start=int(start),n=len(rows),
           mean=transform.mean_.tolist(),scale=transform.scale_.tolist(),coef=[],bias=[],counts=[])
    for aim in [target==s for s in Y]+[old==s for s in SIDES]:
        model=LogisticRegression(C=.005,max_iter=1000,tol=1e-9).fit(z,aim)
        assert model.n_iter_.max()<1000
        m['coef'].append(model.coef_[0].tolist())
        m['bias'].append(float(model.intercept_[0]))
        m['counts'].append(int(aim.sum()))
    q,_=forecast(m,x[cal.j])
    sign=np.sign(q[:,0]-q[:,1])
    assert not (sign==0).any()
    conf=q[:,:2].max(axis=1)
    assert np.isfinite(conf).all()
    m.update(cuts=[],cal_count=[])
    for s in SIDES:
        a=conf[sign==s]
        m['cal_count'].append(len(a))
        m['cuts'].append(float(np.quantile(a if len(a)>=20 else conf,.30)))
    return m


def predict(name,m,x,g):
    assert g.j.min()>=m['start'] and g.j.max()<m['start']+30*D
    p,old=forecast(m,x[g.j])
    assert np.isfinite(p).all() and np.isfinite(old).all()
    r=g[['venue','year','window','i','j','t',*REF]].copy()
    r[REF]=r[REF].astype(int)
    choose=lambda a:np.where(a[:,0]==a[:,1],r.v23,np.sign(a[:,0]-a[:,1])).astype(int)
    r['block']=name
    r['up'],r['down'],r['other']=p.T
    r['fresh']=choose(old)
    r['all']=choose(p)
    r['cut']=np.where(r['all']==1,*m['cuts'])
    r['select']=np.where(p[:,:2].max(1)>=r.cut,r['all'],0)
    return r


def run(stage,out):
    pinned()
    verify('FEED')
    if stage=='predict':
        verify('WEIGHTS')
    table=calendar()
    out.mkdir(parents=True,exist_ok=False)
    items=[]
    for k,q in table.groupby('venue'):
        b=bars(k)
        x=inputs(b)[PRICE].to_numpy()
        np.testing.assert_array_equal(b.t.values[q.j],q.t)
        if stage=='fit':
            ticks=minute(k,b)
            valid=usable(k,b)
        for name,start,cal,test in cycles(q):
            if stage=='fit':
                m=estimate_model(b,ticks,valid,x,start,cal)
                (out/(name+'.json')).write_text(json.dumps(m,sort_keys=True,allow_nan=False)+'\n')
                print(name,m['n'],m['cal_count'],flush=True)
            else:
                m=json.loads((HERE/'weights'/(name+'.json')).read_text())
                items.append(predict(name,m,x,test))
    if stage=='predict':
        df=pd.concat(items,ignore_index=True)
        assert len(df)==3068 and not df.duplicated(['t','venue']).any()
        df.to_csv(out/'calls.csv',index=False)
        print(df.groupby(['window','venue'])['select'].agg(['size',lambda x:(x!=0).sum()]))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('stage',choices=['fit','predict'])
    p.add_argument('out',type=Path)
    a=p.parse_args()
    run(a.stage,a.out)
