"""Fit on mature paths, freeze all decisions before evaluating any rule."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import json
import subprocess
import sys

from scipy.special import expit
from sklearn.linear_model import LogisticRegression

from archive import HERE, load, np, pd, STEP

WAVE = HERE.parent/'wave'
sys.path.insert(0,str(WAVE))
from clocks_wave import market, read, pinned, D, H, START, GROUPS

GZIP = dict(method='gzip',mtime=0)
NAMES = ('btc','breadth','stale')
ALT = None


def check(*tags):
    pinned('CALLS','RESULTS','AUDIT')
    for tag in ('INPUTS',*tags):
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],check=True,cwd=HERE)


def features(b,alt):
    close = b.close.where(b.volume>0)
    price, extra = {}, {}
    taps = [df.reindex(b.t.values).reset_index(drop=True) for df in alt.values()]
    for n in (1,3,12,48):
        lo = b.low.rolling(n).min()
        hi = b.high.rolling(n).max()
        span = hi-lo
        price[f'return{n}'] = close/close.shift(n)-1
        price[f'position{n}'] = ((close-lo)/span).where(span.ne(0),0.5)
        price[f'range{n}'] = span/close
        if n==1:
            continue
        returns, flows = [], []
        for q in taps:
            # A missing bar invalidates the whole relevant window.
            ret = q.price/q.price.shift(n)-1
            returns.append(ret.where(q.price.rolling(n+1).count()==n+1))
            flows.append(2*q.buy.rolling(n).sum()/q.volume.rolling(n).sum()-1)
        extra[f'flow{n}'] = np.median(flows,axis=0)
        extra[f'median{n}'] = np.median(returns,axis=0)
        extra[f'breadth{n}'] = np.mean(np.sign(returns),axis=0)
        extra[f'relative{n}'] = extra[f'median{n}']-price[f'return{n}']
    a = pd.DataFrame(price)
    e = pd.DataFrame(extra)
    return [a]+[pd.concat([a,e.shift(lag)],axis=1) for lag in [1,2]]


def margin(model,x):
    z = ((x-model['center'])/model['scale']).clip(-5,5)
    p = expit(z@np.asarray(model['coef']).T+model['bias'])
    return p[:,0]-p[:,1]


def fit(frame,train,cal,m):
    x = frame.to_numpy()
    z = x[train]
    mu,sd = z.mean(0),z.std(0)
    assert (sd>0).all()
    z = ((z-mu)/sd).clip(-5,5)
    start = (train+1)*5
    p0 = m[start+2,0].astype(np.int64)
    p1 = m[start+59,3].astype(np.int64)
    assert (p0>0).all() and (p1>0).all()
    model = dict(columns=list(frame),center=mu.tolist(),scale=sd.tolist(),coef=[],bias=[],counts=[])
    for s in (1,-1):
        target = s*(p1-p0)*10000 > 14*p0
        clf = LogisticRegression(C=.01,tol=1e-9,max_iter=500).fit(z,target)
        assert clf.n_iter_[0]<500
        model['counts'].append(int(sum(target)))
        model['coef'].append(clf.coef_[0].tolist())
        model['bias'].append(clf.intercept_[0].item())
    scores = margin(model,x[cal])
    model['threshold'] = np.quantile(np.c_[scores,-scores],.9995,axis=0).tolist()
    return model


def vote(score,threshold):
    side = np.sign(score)
    selected = np.abs(score)>=np.where(side>0,threshold[0],threshold[1])
    return np.where(selected & np.isfinite(score),side,0).astype(int)


def cap(q,y,rule):
    last = -D
    state = []
    for j,raw in zip(q.j,q[rule+'_raw'],strict=True):
        if raw==0:
            flag = 'none'
        elif j-last<H:
            flag = 'cooldown'
        elif j//D==last//D:
            flag = 'daily'
        else:
            last = j
            excluded = y in (2024,2025) and j//D in (364,454) and j%D>=D-H
            flag = 'boundary' if excluded else 'sent'
        state.append(flag)
    return state


def run_one(task):
    k,y,out = task
    b,m,v,x = market(k,y)
    f = features(b,ALT)
    ready = np.isfinite(x.values).all(1)
    ok = ready & np.isfinite(f[1].values).all(1)
    old = read(WAVE/'calls.csv.gz').query("venue==@k and year==@y and old=='sent'")
    pieces,records = [],[]
    for day in range(275,len(b)//D,30):
        base = day*D
        split = (day-60)*D
        t = np.arange((day-275)*D,split-H)
        train = t[ok[t]&v[t]]
        c = np.arange(split,base-H)
        cal = c[ok[c]]
        assert train[-1]+H<split and cal[-1]+H<base
        index = np.arange(base,min(base+30*D,len(b)-H))
        j = index[ready[index]]
        d = dict(venue=k,year=y,day=day,n_train=len(train),last_train=int(train[-1]),
                 n_cal=len(cal),last_cal=int(cal[-1]),n_test=len(index),ready=len(j),
                 valid=int(ok[j].sum()))
        q = pd.DataFrame(dict(venue=k,year=y,day=day,j=j,t=b.t.values[j]))
        q['old'] = old.set_index('j').dual.reindex(j,fill_value=0).values
        q['hour'] = np.sign(f[0].return12.values[j]).astype(int)
        models = {}
        for i,rule in enumerate(NAMES):
            if rule!='stale':
                models[rule] = fit(f[i],train,cal,m)
            model = models['breadth' if rule=='stale' else rule]
            a = f[i].values[j]
            z = np.full(len(a),np.nan)
            mask = np.isfinite(a).all(1) if rule=='stale' else ok[j]
            z[mask] = margin(model,a[mask])
            q[rule+'_score'] = z
            q[rule+'_raw'] = vote(z,model['threshold'])
            d[rule+'_count'] = int(q[rule+'_raw'].ne(0).sum())
        records.append(d)
        (out/'models'/f'{k}-{y}-{day}.json').write_text(
            json.dumps(dict(block=d,models=models),sort_keys=True,allow_nan=False)+'\n')
        keep = q.old.ne(0) | q[[r+'_raw' for r in NAMES]].ne(0).any(axis=1)
        pieces.append(q[keep])
    q = pd.concat(pieces,ignore_index=True)
    np.testing.assert_array_equal(q.j[q.old.ne(0)],old.j)
    for r in NAMES:
        q[r] = cap(q,y,r)
    print(k,y,len(old),[int(sum(q[r]=='sent')) for r in NAMES],flush=True)
    return q,records


def freeze(cache,out):
    global ALT
    check()
    ALT = load(cache)
    (out/'models').mkdir(parents=True,exist_ok=False)
    from multiprocessing import get_context
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as pool:
        parts,meta = zip(*pool.map(run_one,[(k,y,out) for k,y in GROUPS]))
    actions = pd.concat(parts,ignore_index=True)
    assert actions.old.ne(0).sum()==6087 and not actions.duplicated(['venue','t']).any()
    actions.to_csv(out/'actions.csv.gz',index=False,compression=GZIP)
    pd.DataFrame([d for batch in meta for d in batch]).to_csv(out/'blocks.csv',index=False)


if __name__=='__main__':
    freeze(Path(sys.argv[1]),Path(sys.argv[2]))
