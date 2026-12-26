"""Separate implementation of fitting (Newton), logistic scoring, past counts and cooldown."""
from pathlib import Path
import sys
import gzip
import json
from hashlib import sha256
import numpy as np
import pandas as pd
from check_inputs import series, M
from audit_inputs import BEGIN, END, TEST, DAY

NAMES = ('G','R','J','U','A','K','N')
METHODS = ('G','R','J','U','A','V','N','rare')


def logistic(x):
    return 1/(1+np.exp(-x))


def refit(x, y, saved):
    # Penalty on slopes only, inverse regularization C=.01.
    penalty = np.full(x.shape[1],100.)
    penalty[0] = 0.
    def residual(w):
        return x.T @ (logistic(x@w)-y)+penalty*w
    gradient = abs(residual(saved)).max()/len(x)
    assert gradient < 1e-5, gradient
    value = np.zeros_like(saved)
    for _ in range(40):
        p = logistic(x@value)
        second = (x.T*(p*(1-p)))@x+np.diag(penalty)
        value -= np.linalg.solve(second,residual(value))
        if np.max(np.abs(residual(value)))<1e-8:
            break
    assert np.max(np.abs(residual(value)))<1e-8
    return value,gradient


def independent_fit(q, tag, raw, base, weights, samples, groups):
    cut = q-121*DAY
    train = (raw.t.values >= q-661*DAY)&(raw.t.values < cut-35*M)
    possible = raw.i.values[train]
    starts = np.column_stack([possible+2,possible+5])
    ends = starts+30
    have = (base[starts,5]>0).all(1)&(base[ends,5]>0).all(1)
    train[train] = have
    assert base[ends[have],0].max() < cut
    answer = np.sign(base[ends[have],1] - base[starts[have],1]).sum(1)
    y = np.column_stack([answer==2,answer==-2]).astype(np.int64)
    record = np.column_stack([raw.t.values[train],y]).astype('<i8')
    history = samples.loc[q,tag]
    assert len(y)==history.n and (~have).sum()==history.unusable
    assert sha256(record.tobytes()).hexdigest()==history.labels_sha256
    matrix = raw.iloc[:,3:].to_numpy()
    low,high = np.percentile(matrix[train], [.5,99.5], axis=0)
    clipped = np.minimum(np.maximum(matrix,low),high)
    center = np.mean(clipped[train], axis=0)
    sd = np.sqrt(((clipped[train]-center)**2).mean(0))
    sd[high==low]=1
    np.testing.assert_allclose([low,high,center,sd],weights['scale'],rtol=1e-12,atol=1e-11)
    normalized = (clipped-center)/sd
    repeated = {}
    errors = []
    for key, vectors in weights['coef'].items():
        columns = 31 if key in ('G','R','J') else 24
        X = np.column_stack([np.ones(len(raw)),normalized[:,:columns],raw.state==2,raw.state==1])[train]
        ids = raw.state.values[train]
        if key=='J':
            ids = (raw.t.values[train]//DAY)%3
        if len(vectors)==1:
            ids = np.zeros(len(y))
        repeated[key] = []
        for j, saved in enumerate(vectors):
            mask = ids==j
            truth = y[mask]
            g = groups.loc[q,key,j]
            assert g['n']==mask.sum() and g.up==truth[:,0].sum() and g.down==truth[:,1].sum()
            assert g.fallback==0 and g['n']>=80 and 0<min(g.up,g.down)<=max(g.up,g.down)<g['n']
            fitted = []
            for direction in range(2):
                beta = np.array(saved[direction])
                w,r = refit(X[mask],truth[:,direction],beta)
                err = abs(w-beta).max()
                assert err<2e-4, err
                fitted.append(w)
                errors.append(dict(start=q,model=key,cell=j,side=1-2*direction,
                                   n=len(truth),residual=r,max_weight_error=err))
            repeated[key].append(fitted)
    return repeated, errors


def produce(raw, q, stop, cfg, fresh, key, new):
    sel = (raw.t>=q-120*DAY)&(raw.t<stop)
    part = raw[sel]
    t = part.t.values
    key0 = 'A' if key=='V' else key
    dataset = 'extended' if key=='N' else 'common'
    params = cfg[dataset]
    model = np.asarray(fresh[dataset][key0] if new else params['coef'][key0])
    w = model.shape[2]-3
    lo,hi,c,s = np.asarray(params['scale'])[:,:w]
    u = np.maximum(lo,np.minimum(part.iloc[:,3:3+w].values,hi))
    state = part.state.to_numpy()
    x = np.column_stack([np.ones(len(t)),(u-c)/s,state==2,state==1])
    group = t//DAY%3 if key=='J' else state%len(model)
    values = logistic(np.einsum('ik,ijk->ij',x,model[group]))
    signed = np.rint(np.diff(-values,axis=1).ravel()*1e8).astype(int)
    keep = t>=q
    size = np.zeros(len(t),dtype=int)
    not_less = np.zeros(len(t),dtype=int)
    for j in range(3):
        for side in (-1,1):
            rows = np.flatnonzero((state==j)&(signed*side>0))
            time, magnitude = t[rows], np.abs(signed[rows])
            lower = np.searchsorted(time,time-120*DAY)
            size[rows] = np.arange(len(rows))-lower
            for n in range(np.searchsorted(time,q),len(rows)):
                not_less[rows[n]] = np.count_nonzero(magnitude[lower[n]:n] >= magnitude[n])
    return np.column_stack([t,signed,size,not_less])[keep]


def decide(data, method):
    time,value,n,ge = data.T
    rows = np.flatnonzero((n>=80)&(ge<=(4 if method=='rare' else 19))&(value!=0))
    act = np.zeros(len(time),int)
    act[rows] = -1
    i = 0
    while i<len(rows):
        act[rows[i]]=1
        i = np.searchsorted(time[rows],time[rows[i]]+3600000)
    return act


def run(cache, derived, fits, locked, out):
    assert __debug__
    models = json.loads(gzip.decompress((fits/'weights.json.gz').read_bytes()))
    common, ext = [pd.read_csv(derived/name,float_precision='round_trip')
                   for name in ('features.csv.gz','extended.csv.gz')]
    samples = pd.read_csv(fits/'training.csv').set_index(['start','universe'])
    groups = pd.read_csv(fits/'groups.csv').set_index(['start','method','group'])
    archive = pd.read_csv(locked/'calls.csv.gz')
    np.testing.assert_array_equal(archive[['t','i','state']].values,ext[ext.t>=BEGIN].values[:,:3])
    np.testing.assert_array_equal(archive[['s15','s240']].values,
                           np.sign(ext.loc[ext.t>=BEGIN,['r15','r240']].values))
    assert np.array_equal(archive['common'].values,archive.t.isin(common.t).astype(int))
    p = series(cache,'perp')
    pieces = {(key,new):[] for key in METHODS for new in (True,False)}
    coeff = []
    points = sorted(map(int,models))
    assert len(points)==16 and points[0]==BEGIN
    for q,stop in zip(points,points[1:]+[END]):
        assert int((pd.Timestamp(q,unit='ms')+pd.DateOffset(months=3)).value/1e6)==stop
        params = models[str(q)]
        fresh = {}
        for tag,raw in [('common',common),('extended',ext)]:
            solution, errors = independent_fit(q,tag,raw,p,params[tag],samples,groups)
            fresh[tag] = solution
            coeff.extend(errors)
        for name,new in pieces:
            if name!='rare':
                raw = ext if name in ('V','N') else common
                pieces[name,new].append(produce(raw,q,stop,params,fresh,name,new))
        print(pd.Timestamp(q,unit='ms').strftime('%Y-%m'), 'verified', flush=True)
    checks = []
    for method in METHODS:
        key = 'R' if method=='rare' else method
        selected = archive if key in ('V','N') else archive[archive.common==1]
        old = np.concatenate(pieces[key,False])
        alternative = np.concatenate(pieces[key,True])
        vals = selected[['t',key,key+'_n',key+'_ge']].values
        np.testing.assert_array_equal(old,vals)
        x,y = (decide(data,method) for data in [old,alternative])
        np.testing.assert_array_equal(x,selected[method+'_act'].values)
        valid = old[:,0]>=TEST
        for period,use in [('primary',valid),('early',~valid)]:
            flips = np.sign(old[:,1])!=np.sign(alternative[:,1])
            checks.append(dict(key=method,period=period,n=int(use.sum()),released=int((use&(x==1)).sum()),
                  alternate_added=int((use&(x!=1)&(y==1)).sum()),alternate_lost=int((use&(x==1)&(y!=1)).sum()),
                  alternate_flips=int((use&flips).sum()),alternate_alert_flips=int((use&(x==1)&flips).sum()),
                  max_score_error=int(abs(old[use,1]-alternative[use,1]).max())))
    audit = pd.DataFrame(coeff)
    assert len(audit)==480
    audit.to_csv(out/'newton.csv',index=False,float_format='%.8g')
    pd.DataFrame(checks).to_csv(out/'rank_check.csv',index=False)
    print(len(audit),'models',audit.residual.max(),audit.max_weight_error.max())
    print(pd.DataFrame(checks).to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
