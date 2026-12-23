"""Stage one. Estimate the chance of reaching the level, then mix conditional directions."""
from concurrent.futures import ProcessPoolExecutor
from scipy.special import expit,softmax
from sklearn.linear_model import LogisticRegression
from reach_data import (HERE,Path,check,sys,json,pd,np,read,build,CASES,SMALL,FULL,SLOW,
                        STATES,GZIP)
MODES = {'distance':SMALL,'reach':FULL,'slow':SLOW}


def head(x,y,w):
    n = float(w.sum())
    if n<30 or len(np.unique(y))==1:
        return dict(const=float((np.dot(y,w)+1)/(n+2)))
    fit = LogisticRegression(C=.05,tol=1e-10,max_iter=1000).fit(x,y,sample_weight=w)
    assert fit.n_iter_[0]<1000
    return dict(classes=fit.classes_.astype(int).tolist(),beta=fit.coef_.tolist(),bias=fit.intercept_.tolist())


def train(t,cols):
    x = t[cols].values
    w = t.weight.to_numpy()
    a = np.average(x,weights=w,axis=0)
    std = np.sqrt(np.average((x-a)**2,weights=w,axis=0))
    std[std==0]=1
    z = np.clip((x-a)/std,-5,5)
    code = t.code.values
    h = dict(cols=cols,n=len(t),mass=float(sum(w)),center=a.tolist(),scale=std.tolist(),
             state=head(z,code,w),mature=int(t.t.max()+3600000))
    assert h['state']['classes']==list(range(4))
    for i,key in enumerate(STATES):
        use = code==i
        h[key] = {tag:head(z[use],t.sign.values[use]==target,w[use])
                  for target,tag in [(1,'toward'),(-1,'back')]}
    return h


def predict(a,h,cols):
    z = np.clip((a[cols].values-h['center'])/h['scale'],-5,5)
    def logits(model):
        return z@np.asarray(model['beta']).T+model['bias']
    state = softmax(logits(h['state']),axis=1)
    p = dict(zip(STATES,state.T,strict=True))
    for key in ['toward','back']:
        total = np.zeros(len(a))
        for name in STATES:
            f = h[name][key]
            total += p[name]*(f['const'] if 'const' in f else expit(logits(f)[:,0]))
        p[key] = total
    return p


def forecast(q,models):
    a = q.copy()
    for mode,cols in MODES.items():
        h = models['distance' if mode=='distance' else 'reach']
        assert h['mature']<q.t.min()
        p = predict(q,h,cols)
        for tag,values in p.items():
            if mode!='distance':
                values = np.where(q.ready,values,a['distance_'+tag])
            a[mode+'_'+tag] = values
        a[mode] = np.where(a[mode+'_toward']>a[mode+'_back'],a.u,-a.u)
    a['away'],a['toward'] = -a.u,a.u
    return a


def run(out):
    check()
    with ProcessPoolExecutor(2) as pool:
        parts = list(pool.map(build,CASES))
    trainset,cal,test = [pd.concat([v for v in batch if v is not None],ignore_index=True)
                         for batch in zip(*parts)]
    assert trainset.t.max()+3600000<cal.t.min() and cal.t.max()+3600000<test.t.min()
    assert not test.duplicated(['venue','clock','t']).any()
    assert not set(['sign','code','reversal','state','exit','complete'])&(set(cal)|set(test))
    models,forecasts,cals = {},[],[]
    for (k,u),t in trainset.groupby(['venue','u']):
        key = f'{k}_{u}'
        def subset(q):
            return q[(q.venue==k)&(q.u==u)]
        models[key] = h = dict(distance=train(t,SMALL),reach=train(t[t.ready],FULL))
        forecasts.append(forecast(subset(test),h))
        cals.append(forecast(subset(cal),h))
    a = pd.concat(forecasts).sort_index()
    out.mkdir(exist_ok=False)
    (out/'weights.json').write_text(json.dumps(models,sort_keys=True,allow_nan=False)+'\n')
    for name,f in [('fit',trainset),('cal',pd.concat(cals).sort_index()),('calls',a)]:
        f.to_csv(out/(name+'.csv.gz'),index=False,compression=GZIP)
    print('fit,cal,test',len(trainset),len(cal),len(a))
    counts = a.assign(turn=a.reach==a.u,changed=a.reach!=a.distance).groupby(['venue','clock','year']).agg(
        n=('t','size'),ready=('ready','sum'),turn=('turn','sum'),changed=('changed','sum'))
    counts.to_csv(out/'counts.csv')
    print(counts.to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))
