"""Freeze both venues without reading any of the final 90 days."""
import argparse
import os
for key in ['OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS']:
    os.environ[key]='1'
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from core import (TRAIN,CAL,H,HISTORY,START,STEP,D,RULE,SIDES,SYMBOL,
                  features,archive,scores,probability,select,baseline,save,digest)
from labels import outcomes


def fit_head(kind,x,y,check):
    if kind=='logit':
        scale = StandardScaler().fit(x)
        fit = LogisticRegression(C=1., max_iter=1000, tol=1e-7).fit(scale.transform(x),y)
        assert fit.n_iter_.max()<1000
        head = dict(mean=scale.mean_.tolist(),scale=scale.scale_.tolist(),
                    coef=fit.coef_.tolist(),bias=fit.intercept_.tolist())
        actual = fit.predict_proba(scale.transform(check))
    else:
        fit = HistGradientBoostingClassifier(max_depth=3, learning_rate=.06, max_iter=80,
                    max_bins=63,min_samples_leaf=100,l2_regularization=2.,
                    random_state=23,early_stopping=False).fit(x,y)
        trees = [[] for _ in range(fit.n_trees_per_iteration_)]
        for stage in fit._predictors:
            for k,tree in enumerate(stage):
                nodes = []
                for i,r in enumerate(tree.nodes):
                    # Leaves self-loop so every depth performs exactly three steps.
                    nodes.append([int(r['feature_idx']),float(r['num_threshold']),
                                  i if r['is_leaf'] else int(r['left']),
                                  i if r['is_leaf'] else int(r['right']),float(r['value'])])
                trees[k].append(nodes)
        head = dict(trees=trees,bias=fit._baseline_prediction.ravel().tolist())
        actual = fit.predict_proba(check)
    head.update(classes=fit.classes_.tolist(),samples=len(x),positive=int(np.sum(y==1)))
    np.testing.assert_allclose(actual,probability(head,check),atol=2e-12,rtol=0)
    return head


def measure(y,idx,sent):
    row = {}
    for s,label in [(1,'long'),(-1,'short')]:
        i = idx[sent==s]
        early = y['direction'][i]==s
        row[label+'_n'] = len(i)
        row[label+'_early'] = int(early.sum())
        row[label+'_fills'] = int(y[s]['valid'][i].sum())
        row[label+'_joint'] = int((early&y[s]['win'][i]).sum())
    row['n'] = row['long_n']+row['short_n']
    row['joint'] = row['long_joint']+row['short_joint']
    row['weak_side'] = min(row['long_joint'],row['short_joint'])
    row['rate'] = row['joint']/max(1,row['n'])
    return row


def run(venue,out):
    b = archive(venue,CAL)
    x = features(b)
    y = outcomes(b)
    tr,ca = np.arange(HISTORY,TRAIN-H),np.arange(TRAIN,CAL-H)
    assert tr[-1]+H<ca[0] and ca[-1]+H<CAL
    xtr,xc = x.values[tr],x.values[ca]
    labels = y['direction'][tr]
    rows = []
    models = {}
    for kind in ['logit','boost','hour']:
        if kind=='hour':
            pred = baseline(b)[ca]
        else:
            heads = {'direction':fit_head(kind,xtr,labels,xc)}
            for s in SIDES:
                mask = labels==s
                heads[str(s)] = fit_head(kind,xtr[mask],y[s]['win'][tr[mask]].astype(int),xc)
            assert heads['direction']['classes']==[-1,0,1]
            assert all(heads[str(s)]['classes']==[0,1] for s in SIDES)
            models[kind] = dict(heads=heads)
            pred,_,_ = scores(models[kind],xc)
        cuts = np.quantile(pred,.98,axis=0).tolist()
        sent,_ = select(pred,cuts,b.t.values[ca])
        row = dict(venue=venue,method=kind,long_cut=cuts[0],short_cut=cuts[1],**measure(y,ca,sent))
        print(row,flush=True)
        rows.append(row)
        if kind!='hour':
            models[kind]['cuts'] = cuts
    best = max(rows[:2],key=lambda r:(r['joint'],r['weak_side'],r['rate'],r['method']=='logit'))
    method = best['method']
    for r in rows:
        r['selected'] = r['method']==method
    model = dict(version='V23-early-1',venue=venue,symbol=SYMBOL[venue],method=method,
                 features=x.columns.tolist(),clock=RULE,score_order=['long','short'],
                 history_start=START,train_end=START+TRAIN*STEP,calibration_end=START+CAL*STEP,
                 last_fit_T=int(b.t.iat[tr[-1]]),last_selection_T=int(b.t.iat[ca[-1]]),
                 train_days=TRAIN//D,calibration_days=(CAL-TRAIN)//D,
                 baseline_cuts=cuts,**models[method])
    save(out/f'{venue}.json',model)
    return rows


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('output',type=Path)
    out=ap.parse_args().output
    out.mkdir(parents=True,exist_ok=False)
    rows = [r for v in SYMBOL for r in run(v,out)]
    pd.DataFrame(rows).to_csv(out/'calibration.csv',index=False)
    save(out/'lock.json',{p.name:digest(p) for p in out.iterdir()})
