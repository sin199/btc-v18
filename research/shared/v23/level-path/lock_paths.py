"""Train on first approaches to actual past ranges. Freeze predictions before scoring."""
from pathlib import Path
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from sklearn.linear_model import LogisticRegression
from scipy.special import softmax, expit

HERE = Path(__file__).resolve().parent
FIRST = HERE.parent/'first-approach'
sys.path.insert(0,str(FIRST))
import decide
from decide import old,REV,read,np,pd,GZIP,D,H

CASES = [(k,y) for k in ['bn','okx'] for y in range(2022,2027)]
LABELS = [-3,-2,-1,0,1,2]
FEATURES = 'gap previous width age density r5 r60 r240 location rv share efficiency'.split()
METHODS = ['path','binary','away','toward','shape']


def check(*tags):
    decide.check('DECISIONS')
    for name in ['INPUTS',*tags]:
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=HERE,check=True)


def grid(k,y,b,x,hour):
    """None enumerates hourly starts for training. 0 and 12 simulate separate 24h clocks."""
    price = np.rint(b[['open','high','low','close']].fillna(0).values*10000).astype('int64')
    valid = ((price.min(1)>0)&(price.max(1)==price[:,1])&(price.min(1)==price[:,2])
             &np.isfinite(b.volume)&(b.volume>0)).to_numpy()
    ready = np.isfinite(x.values).all(1)
    rows,last = [],-D
    train = hour is None
    end = len(price)-H
    for a in range(275*D+(hour or 0)*12,end,12 if train else D):
        if not valid[a-D:a].all():
            continue
        missing = np.flatnonzero(~valid[a:min(a+D,end)])
        stop = a+missing[0] if len(missing) else min(a+D,end)
        prior = price[a-D:a]
        events = []
        for u,col,line in [(1,1,prior[:,1].max()),(-1,2,prior[:,2].min())]:
            if u*(line-prior[-1,3])*400<=line:
                continue
            hits = np.flatnonzero(u*(line-price[a:stop,col])*400<=line)
            if not len(hits):
                continue
            j = a+int(hits[0])
            shape,why = decide.classify(u,2*line,price[j],*price[[j-1,j-12,j-48],3])
            events.append((j,u,line,shape,why))
        if len(events)==2 and events[0][0]==events[1][0]:
            continue
        for j,u,line,shape,why in sorted(events):
            if not shape or not ready[j]:
                continue
            if not train:
                if last>=a or j-last<H:
                    continue
                last = j
                if y in [2024,2025] and any(edge*D-H<=j<edge*D for edge in [365,455]):
                    continue
            rows.append((k,y,'fit' if train else str(hour)+'h',a,j,u,line,shape,why))
    return pd.DataFrame(rows,columns='venue year clock a j u level shape reason'.split())


def inputs(rows,b):
    q = rows.copy()
    a,j,u,line = [q[c].values for c in ['a','j','u','level']]
    hi,lo,c = np.rint(b[['high','low','close']].values.T*10000).astype('int64')
    prev = a[:,None]-np.arange(1,D+1)
    side = np.where(u[:,None]>0,hi[prev],lo[prev])
    q['t'] = b.t.values[j]
    q['gap'] = 10000*u*(line-c[j])/line
    q['previous'] = 10000*u*(line-c[a-1])/line
    q['width'] = (hi[prev].max(1)-lo[prev].min(1))*10000/line
    q['age'] = (side==line[:,None]).argmax(1)
    q['density'] = (np.abs(side-line[:,None])*400<=line[:,None]).mean(1)
    for n in [1,12,48]:
        q['r'+str(n*5)] = u*10000*(c[j]-c[j-n])/c[j-n]
    q['location'] = u*(2*c[j]-hi[j]-lo[j])/(hi[j]-lo[j])
    ids = j[:,None]-np.arange(12)
    q['rv'] = np.sqrt((((c[ids]-c[ids-1])/c[ids-1])**2).sum(1))*10000
    vol = b.volume.to_numpy()[ids]
    q['share'] = vol[:,:3].sum(1)/vol.sum(1)
    length = np.abs(np.diff(c[j[:,None]-np.arange(49)])).sum(1)
    q['efficiency'] = np.divide(u*(c[j]-c[j-48]),length,out=np.zeros(len(j)),where=length>0)
    assert np.isfinite(q[FEATURES].values).all()
    return q


def labels(q,m,offset=2):
    t = 5*(q.j.values+1)
    u,line = q.u.values,q.level.values
    entry = m[t+offset,0].astype('int64')
    mid,end = m[t+54,3].astype('int64'),m[t+59,3].astype('int64')
    window = t[:,None]+np.arange(60)
    near = np.where(u>0,m[window,1].max(1),m[window,2].min(1)).astype('int64')
    touched = u*(near-line)>=0
    move = u*(end-entry)
    out = np.sign(move)
    confirmed = (u*(mid-line)>0)&(u*(end-line)>0)&(move*10000>=15*entry)
    reversed_ = (u*(end-line)<0)&(move*10000<=-15*entry)
    out[confirmed] = 2
    out[reversed_] = -2-touched[reversed_].astype(int)
    return out


def generate(case):
    k,y = case
    b,m,valid,x = old.data(k,y)
    fit = y<=2023
    if fit:
        q = grid(k,y,b,x,None)
        q = inputs(q[valid[q.j.values]].reset_index(drop=True),b)
        q['state'] = labels(q,m)
        q['weight'] = 1/q.groupby('j').j.transform('size')
        assert q.t.max()+3600000<=b.t.iat[-1]
    else:
        q = inputs(pd.concat([grid(k,y,b,x,h) for h in (0,12)],ignore_index=True),b)
        ref = read(FIRST/'locked/alerts.csv.gz')
        ref = ref[(ref.venue==k)&(ref.year==y)&(ref.line=='prior')]
        orig = q[q.clock=='0h']
        for xcol,zcol in [('t','t'),('j','j'),('u','u'),('shape','side')]:
            np.testing.assert_array_equal(orig[xcol],ref[zcol])
        np.testing.assert_array_equal(orig.level*2,ref.level2)
    print(k,y,len(q),q.t.nunique(),flush=True)
    return q


def model(t):
    w = t.weight.to_numpy()
    x = t[FEATURES].values
    mu = np.average(x,weights=w,axis=0)
    sd = np.sqrt(np.average((x-mu)**2,weights=w,axis=0))
    sd[sd==0] = 1
    z = np.clip((x-mu)/sd,-5,5)
    record = dict(center=mu.tolist(),scale=sd.tolist(),n=len(t),effective=float(sum(w)),
                  mature=int(t.t.max()+3600000),freq={str(i):np.average(t.state==i,weights=w) for i in LABELS})
    for name,target in [('path',t.state),('binary',(t.state>0).astype(int))]:
        fit = LogisticRegression(C=.05,tol=1e-10,max_iter=1000).fit(z,target,sample_weight=w)
        assert fit.n_iter_[0]<1000 and (name=='binary' or len(fit.classes_)>2)
        record[name] = dict(classes=fit.classes_.tolist(),coef=fit.coef_.tolist(),intercept=fit.intercept_.tolist())
    return record


def forecast(q,fit):
    assert fit['mature']<q.t.min()
    a = q.copy()
    z = np.clip((q[FEATURES].values-fit['center'])/fit['scale'],-5,5)
    def logits(key):
        h = fit[key]
        return z@np.asarray(h['coef']).T+h['intercept']
    p = softmax(logits('path'),axis=1)
    for i in LABELS:
        classes = fit['path']['classes']
        a['p'+str(i)] = p[:,classes.index(i)] if i in classes else 0.
    a['up_line'] = a.p1+a.p2
    a['back'] = a['p-3']+a['p-2']+a['p-1']
    a['bin_score'] = expit(logits('binary')[:,0])
    a['path'] = np.where(a.up_line>a.back,a.u,-a.u)
    a['binary'] = np.where(a.bin_score>.5,a.u,-a.u)
    a['away'],a['toward'] = -a.u,a.u
    return a


def run(out):
    check()
    with ProcessPoolExecutor(2) as pool:
        sections = list(pool.map(generate,CASES))
    train = pd.concat([s for s in sections if 'state' in s],ignore_index=True)
    tests = pd.concat([s for s in sections if 'state' not in s],ignore_index=True)
    assert train.t.max()+3600000<tests.t.min() and not tests.duplicated(['venue','clock','t']).any()
    models,items = {},[]
    for (k,u),q in tests.groupby(['venue','u']):
        t = train[(train.venue==k)&(train.u==u)]
        models[f'{k}_{u}'] = h = model(t)
        items.append(forecast(q,h))
    a = pd.concat(items).sort_index()
    out.mkdir(exist_ok=False)
    (out/'models.json').write_text(json.dumps(models,allow_nan=False,sort_keys=True)+'\n')
    for name,frame in [('training',train),('calls',a)]:
        frame.to_csv(out/(name+'.csv.gz'),index=False,compression=GZIP)
    counts = a.assign(change=a.path!=a.away,binary_change=a.binary!=a.away,
                      difference=a.path!=a.binary).groupby(['venue','clock','year']).agg(
          n=('j','size'),changed=('change','sum'),binary_changed=('binary_change','sum'),different=('difference','sum'))
    counts.to_csv(out/'counts.csv')
    print(counts.to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))
