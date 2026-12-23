"""Causal range re-entry clock, train-only labels and calibrated alert selection."""
from pathlib import Path
import json,sys,subprocess
from concurrent.futures import ProcessPoolExecutor
from scipy.special import expit
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'first-leg'))
import leg
from leg import (np,pd,read,market,DAY,MIN,D,TAIL,GZIP,HOLDOUT,PERIODS)
STEP = 5*MIN
PRICE = 'r5 r15 r60 beyond inside width prior location share minute'.split()
FIELDS = [s+'_'+a for s in ('oi','ratio') for a in ('r15','r60','accel','level')]
METHODS = ['full','price','stale']


def check(*stage):
    leg.verify('LOCK')
    for tag in ['INPUTS',*stage]:
        subprocess.run(['sha256sum','-c','--quiet',tag+'.sha256'],cwd=HERE,check=True)


def clock(b,m,v):
    h,l,c = np.rint(b[['high','low','close']].fillna(0).values.T*10000).astype('int64')
    j = leg.samples(b,v)
    hist = j[:,None]-np.arange(1,13)
    top,low = h[hist].max(1),l[hist].min(1)
    up,down = h[j]>top,l[j]<low
    far = np.where(up,h[j]-c[j-13],c[j-13]-l[j])
    # The close at T-65 is separately required, since it precedes the 65-minute tape.
    ok = (up^down)&(c[j]<top)&(c[j]>low)&(far*500>=c[j-13])&(c[j-13]>0)&v[j-13]
    chosen,last = [],-6
    for i in np.flatnonzero(ok):
        if j[i]-last>=6:
            last = j[i]
            chosen.append(i)
    u = np.where(up[chosen],1,-1)
    edge = np.where(u==1,top[chosen],low[chosen])
    span = top[chosen]-low[chosen]
    j = j[chosen]
    prev = c[j-1]
    peak = np.where(u==1,h[j],l[j])
    idx = 5*(j[:,None]+1)-np.arange(1,6)
    last_min = 5-np.where(u[:,None]==1,m[idx,1],-m[idx,2].astype('int64')).argmax(1)
    frame = pd.DataFrame(dict(j=j,t=b.t.values[j],side=-u,edge=edge))
    for n in (1,3,12):
        frame['r'+str(5*n)] = u*10000*(c[j]-c[j-n])/c[j-n]
    frame['beyond'] = 10000*u*(peak-edge)/prev
    frame['inside'] = 10000*u*(edge-c[j])/prev
    frame['width'] = 10000*(h[j]-l[j])/prev
    frame['prior'] = 10000*span/prev
    frame['location'] = -u*(2*c[j]-h[j]-l[j])/(h[j]-l[j])
    volume = b.volume.values[j[:,None]-np.arange(12)]
    frame['share'] = volume[:,0]/volume.sum(1)
    frame['minute'] = last_min
    assert np.isfinite(frame[PRICE]).all().all()
    return frame


def append_metrics(a,source):
    for lag,prefix in [(1,''),(2,'lag_')]:
        ix = a.t.values[:,None]-(lag+np.arange(13))*STEP
        z = source.reindex(ix.ravel()).values.reshape(len(a),13,2)
        for field,data in zip(('oi','ratio'),z.transpose(2,0,1)):
            x = np.log(data)
            recent = x[:,0]-x[:,3]
            a[prefix+field+'_r15'] = recent
            a[prefix+field+'_r60'] = x[:,0]-x[:,12]
            a[prefix+field+'_accel'] = recent-(x[:,3]-x[:,12])/3
            a[prefix+field+'_level'] = x[:,0]-np.log(data[:,1:].mean(axis=1))
    a['ready'] = np.isfinite(a[FIELDS+['lag_'+col for col in FIELDS]].values).all(1)
    return a


def train_labels(a,m):
    idx = (a.j.values+1)*5+2
    p = m[idx,0].astype(np.int64)
    pos = a.side.values[:,None]*(m[idx[:,None]+np.arange(30),3]-p[:,None])>0
    return a.assign(hit=pos[:,14],sustained=pos[:,14]&(pos.sum(1)>=16))


def estimate(t,cols):
    x = t[cols].values
    mu,sd = x.mean(0),x.std(0)
    sd[sd==0]=1
    z = np.clip((x-mu)/sd,-5,5)
    h = dict(mean=mu.tolist(),sd=sd.tolist(),cols=cols,n=len(t),mature=int(t.t.max()+60*MIN))
    for key in ['hit','sustained']:
        model = LogisticRegression(C=.01,tol=1e-10,max_iter=1000).fit(z,t[key])
        assert max(model.n_iter_)<1000
        h[key] = [model.intercept_.item(),*model.coef_[0].tolist()]
    return h


def predict(a,h,lag=False):
    cols = [('lag_'+c if lag and c in FIELDS else c) for c in h['cols']]
    x = np.clip((a[cols].values-h['mean'])/h['sd'],-5,5)
    return sum(expit(x@v[1:]+v[0]) for v in [np.array(h[key]) for key in ('hit','sustained')])/2


def select(test,cal,fit):
    q = test.copy()
    cuts,params = [],{}
    for key in METHODS:
        q[key+'_score'] = np.nan
        q[key+'_pass'] = False
    for side in (1,-1):
        def eligible(a):
            return a[a.ready&(a.side==side)]
        t,c,f = [eligible(a) for a in [fit,cal,q]]
        assert t.t.max()+60*MIN<c.t.min() and c.t.max()<f.t.min()
        meta = dict(side=side,n_train=len(t),n_cal=len(c),n_test=len(f),
                    hit=int(t.hit.sum()),sustained=int(t.sustained.sum()))
        enough = len(t)>=150 and len(c)>=60 and min(t.hit.nunique(),t.sustained.nunique())==2
        if enough:
            for mode,cols in [('price',PRICE),('full',PRICE+FIELDS)]:
                h = estimate(t,cols)
                cutoff = float(np.quantile(predict(c,h),.95,method='higher'))
                h['cutoff'] = meta[mode] = cutoff
                params[f'{side}_{mode}'] = h
                for key in (['full','stale'] if mode=='full' else ['price']):
                    s = predict(f,h,lag=key=='stale')
                    q.loc[f.index,key+'_score'] = s
                    q.loc[f.index,key+'_pass'] = s>=cutoff
        cuts.append(meta)
    for key in METHODS:
        flag = q[key+'_pass']
        days = (q.t-1)//DAY
        q[key] = flag&~days.where(flag).duplicated()
        assert not days[q[key]].duplicated().any()
    return q,cuts,params


def build(k):
    metrics = read(HERE/'data/metrics.csv.gz').set_index('t')
    parts = []
    for year in [2022,2023,*HOLDOUT]:
        b,m,v,_ = market(k,year)
        a = append_metrics(clock(b,m,v),metrics).assign(venue=k,year=year)
        if year in (2022,2023):
            boundary = 455*D if year==2023 else len(b)
            train = a[(a.j+12<boundary)&v[a.j.values]&a.ready]
            parts.append(train_labels(train,m))
            if year==2023:
                cal = a[a.j>=boundary].copy()
        else:
            parts.append(a)
    fit = pd.concat(parts[:2],ignore_index=True)
    test = pd.concat(parts[2:],ignore_index=True)
    assert fit.t.max()+60*MIN<cal.t.min() and cal.t.max()<test.t.min()
    assert test.t.is_monotonic_increasing and test.t.is_unique
    q,thresholds,h = select(test,cal,fit)
    return fit,cal,q,pd.DataFrame(thresholds).assign(venue=k),h


def run(out):
    check('DATA')
    with ProcessPoolExecutor(2) as pool:
        parts = list(pool.map(build,['bn','okx']))
    out.mkdir(exist_ok=False)
    for i,tag in enumerate(['training','calibration','calls','cuts']):
        a = pd.concat([p[i] for p in parts],ignore_index=True)
        if tag=='cuts':
            a.to_csv(out/'cuts.csv',index=False)
            print(a.to_string(index=False))
            continue
        a.to_csv(out/(tag+'.csv.gz'),index=False,compression=GZIP)
        if tag=='calls':
            info = a.assign(candidates=1).groupby(['venue','year'])[['candidates','ready',*METHODS]].sum()
            info.to_csv(out/'counts.csv')
            print(info.to_string())
    models = dict(zip(['bn','okx'],[p[4] for p in parts]))
    (out/'models.json').write_text(json.dumps(models,sort_keys=True,allow_nan=False)+'\n')


if __name__=='__main__':
    run(Path(sys.argv[1]))
