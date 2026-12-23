"""Foresee reliability while keeping each original alert direction."""
import argparse
import json
from pathlib import Path

from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from lock_precision import (HERE,KEY,FIELDS,DAY,HOUR,GZIP,pin,read,np,pd,all_inputs,
                            qualify,transform)
from score_precision import stats,paired,opportunity


def inputs(q):
    s=q.dual.to_numpy()
    raw=q[FIELDS[:4]].values*s[:,None]
    agree=q.hour.to_numpy()*s
    return np.c_[raw,agree,s]


def freeze_path(out):
    pin('ACTIONS','RESULTS')
    f=all_inputs()
    windows=json.loads((HERE/'predictions/models.json').read_text())
    planned=read(HERE/'predictions/actions.csv.gz')
    records, rows, models=[],[],[]
    for k,g in f.groupby('venue',sort=False):
        a=inputs(g)
        t=g.t.to_numpy()
        correct=(g.truth==g.dual).to_numpy()
        for w in windows:
            if w['venue']!=k:
                continue
            start,cal,test=w['train_from'],w['cal_from'],w['t0']
            tr=np.flatnonzero((t>=start)&(t+HOUR<cal)&g.truth.ne(0))
            ca=np.flatnonzero((t>=cal)&(t+HOUR<test))
            te=np.flatnonzero((t>=test)&(t<test+30*DAY))
            assert len(te) and len(tr)==w['train'] and len(ca)==w['cal']
            avg=a[tr].mean(0)
            std=a[tr].std(0)
            model={name:w[name] for name in ('venue','t0','cal_from','train_from','train','cal',
                                              'last_train','last_cal','utc0')}
            model.update(mean=avg.tolist(),scale=np.where(std>1e-12,std,1.).tolist())
            clf=LogisticRegression(C=.05,solver='lbfgs',tol=1e-10,max_iter=1000)
            clf.fit(transform(model,a[tr]),correct[tr])
            assert clf.n_iter_[0]<1000
            model.update(weights=clf.coef_[0].tolist(),intercept=float(clf.intercept_[0]))
            conf=expit(transform(model,a[ca])@model['weights']+model['intercept'])
            model=qualify(model,g.dual.values[ca],conf,g.truth.values[ca])
            q=g.iloc[te][KEY+['sample']].copy()
            q['block']=test
            q['week']=(t[te]-w['utc0'])//(7*DAY)
            q['vote']=g.dual.values[te]
            q['confidence']=expit(transform(model,a[te])@model['weights']+model['intercept'])
            q['high']=False
            q['verified']=False
            for side in (1,-1):
                config=model['gates'][str(side)]
                yes=(q.vote==side)&q.confidence.ge(config['cut'])
                q.loc[yes,'high']=True
                q.loc[yes,'verified']=config['enabled']
                rows.append(dict(venue=k,block=test,side=side,**config))
            models.append(model)
            records.append(q)
    result=pd.concat(records,ignore_index=True)
    pd.testing.assert_frame_equal(result[KEY+['sample','block','week']],planned[KEY+['sample','block','week']])
    out.mkdir(exist_ok=False,parents=True)
    result.to_csv(out/'actions.csv.gz',index=False,compression=GZIP)
    (out/'models.json').write_text(json.dumps(models,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
    pd.DataFrame(rows).to_csv(out/'calibration.csv',index=False)


def grade(out):
    pin('ACTIONS','RESULTS','PRESERVE')
    locked=read(HERE/'preserve/actions.csv.gz')
    f=locked.merge(all_inputs(),on=KEY+['sample'],validate='1:1')
    assert len(f)==len(locked)
    summary,comparisons,coverage=[],[],[]
    for (k,sample),q in f.groupby(['venue','sample'],sort=False):
        meta=dict(venue=k,sample=sample)
        summary.extend(dict(**meta,**r) for r in stats(q) if r['mode'] in ('old','high','verified'))
        coverage.extend(dict(**meta,**r) for r in opportunity(k,sample,q)
                        if r['mode'] in ('old','high','verified'))
        for group in ('high','verified'):
            for side in (0,1,-1):
                r=paired(q,group,side)
                if r is not None:
                    comparisons.append(dict(**meta,**r))
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in [('summary',summary),('paired',comparisons),('coverage',coverage)]:
        pd.DataFrame(rows).to_csv(out/f'{name}.csv',index=False)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('stage',choices=['freeze','score'])
    p.add_argument('out',type=Path)
    args=p.parse_args()
    (freeze_path if args.stage=='freeze' else grade)(args.out)
