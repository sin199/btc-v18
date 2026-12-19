"""V22-04. Explicit decision clocks. No optimization or rule selection on test."""
from pathlib import Path
import sys
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'v22-first'))
from tape import np,pd,read,tape,T,F,M,D,CUT,N
from source22 import settlements,net,universe

H = (30,45,60)
SOURCES = ('legacy','refit')
VENUES = ('bn','okx')


def state(b,q,i,s):
    """i is the last completed 5m bar. Only trade quantities before its close."""
    c = b[:,4]
    r = np.arange(-12,1)
    window = c[i[:,None]+r]
    path = np.diff(window,axis=1)
    distance = abs(path).sum(axis=1)
    efficiency = s*path.sum(axis=1)/np.maximum(distance,1e-8)
    high = b[i[:,None]+r[1:],2].max(axis=1)
    low = b[i[:,None]+r[1:],3].min(axis=1)
    idx = i[:,None]+np.arange(1-D,1)
    daily = b[idx,5]
    chg = (c[idx]/c[idx-1]-1)*1e4
    vol = np.sqrt((chg**2).mean(1))
    hour = np.sqrt((chg[:,-12:]**2).mean(1))
    x = dict(side=s,eff=efficiency,chop=(abs(efficiency)<.30).astype(int),
             location=s*(2*c[i]-high-low)/np.maximum(high-low,1e-8),
             amplitude=1e4*(high-low)/c[i],vol=hour,
             vol_rel=hour/np.maximum(vol,1e-8),
             activity=daily[:,-12:].mean(1)/daily.mean(1),
             last_volume=daily[:,-1]/daily.mean(1),
             basis=s*(c[i]/b[i,7]-1)*1e4,mark=s*(c[i]/b[i,8]-1)*1e4)
    for k in (1,6,12):
        x[f'move{k*5}'] = s*(c[i]/c[i-k]-1)*1e4
    for k in (5,15):
        v,buy = q[5*(i[:,None]+1)+np.arange(-k,0)].sum(axis=1).T
        x[f'flow{k}'] = s*(2*buy/v-1)
        x[f'missing{k}'] = (~np.isfinite(v)).astype(int)
    return pd.DataFrame(x)


def review(x,b,f,risk=True):
    i,s = f.i.to_numpy(),f.side.to_numpy()
    more = dict(first5=s*1e4*(b[i+1,4]/b[i,4]-1),
                buffer=s*1e4*(b[i+1,4]/f.limit.to_numpy()-1),
                valid=f.valid.to_numpy(int),direction=f.direction.to_numpy(),
                passed=f.passed.to_numpy(int))
    if risk:
        more.update(danger=f.danger.to_numpy(),risk=f.risk.to_numpy(int))
    return x.assign(**more)


def half(z,b,m,q,i,s):
    new = state(b,q,i+6,s)
    a = m[5*(i+1)+1,0]
    j = i[:,None]+np.arange(1,7)
    updated = new[['eff','vol','location','move5','move30','activity',
                   'basis','flow5','flow15','missing5','missing15']].add_prefix('now_')
    lead = s*1e4*(b[i+6,4]/a-1)
    adverse = np.min(s[:,None]*(b[j,4]/a[:,None]-1)*1e4,axis=1)
    return pd.concat([z,updated],axis=1).assign(lead=lead,adverse=adverse,
                                               delta_eff=new.eff-z.eff)


def prices(m,i,w,h):
    start = (i+1)*5+w
    a = m[start,0] if w else m[start-1,3]
    y = m[start+h-1,3]
    return a,y


def targets(f,b,m):
    i,s = f.i.to_numpy(),f.side.to_numpy()
    y = {}
    for prefix,w in (('d',1),('fresh',6)):
        for h in H:
            a,end = prices(m,i,w,h)
            y[prefix+str(h)] = s*(end-a)>0
        y[prefix+'all'] = np.logical_and.reduce([y[prefix+str(h)] for h in H])
    a,end = prices(m,i,31,30)
    y['second'] = s*(end-a)>0
    y['lost'] = np.any(s[:,None]*(b[i[:,None]+np.arange(2,7),4]-
                          f.limit.to_numpy()[:,None])<=0,axis=1)
    return pd.DataFrame(y).astype(int)


# Name, information set, target. Baselines are nested where applicable.
RUNS = [
    ('p30','start','d30'),('p45','start','d45'),('p60','start','d60'),
    ('p_all','start','dall'),
    ('update_no_risk','review0','dall'),('update','review','dall'),
    ('new_no_risk','review0','freshall'),('new','review','freshall'),
    ('base_end','price','d60'),('p_end','half','d60'),
    ('base_second','price','second'),('p_second','half','second')
]


def matrix(f,b,m,q):
    i,s = f.i.to_numpy(),f.side.to_numpy()
    x = state(b,q,i,s)
    z = review(x,b,f)
    halfhour = half(z,b,m,q,i,s)
    return dict(start=x,review0=review(x,b,f,False),review=z,
                price=halfhour[['side','lead']],half=halfhour)


def fit(f,b,m,q):
    tr = (f.i<CUT-14).to_numpy()
    te = (f.i>=CUT).to_numpy()
    assert f.i.min()>=185*D and f.i.max()<N-12 and f.i.is_monotonic_increasing
    assert ((f.i[tr].max()+1)*5+66)<CUT*5
    sets = matrix(f,b,m,q)
    y = targets(f,b,m)
    scores,weights = {},[]
    for name,key,target in RUNS:
        x = sets[key]
        med = x[tr].median()
        v = x.fillna(med).to_numpy(float)
        mean = v[tr].mean(axis=0)
        sd = v[tr].std(axis=0)
        sd[sd<1e-10] = 1.
        z = np.clip((v-mean)/sd,-5,5)
        assert np.isfinite(z).all()
        model = LogisticRegression(C=.01,max_iter=1000,tol=1e-9)
        model.fit(z[tr],y[target][tr])
        assert model.n_iter_[0]<1000
        scores[name] = model.predict_proba(z[te])[:,1]
        weights.append(pd.DataFrame(dict(model=name,info=key,target=target,n=int(tr.sum()),
            feature=x.columns,median=med.to_numpy(),mean=mean,scale=sd,weight=model.coef_[0],
            intercept=model.intercept_[0])))
    for target in ['dall','d30','d45','d60']:
        base = {}
        for side in [-1,1]:
            sub = y[target][tr & (f.side==side)]
            base[side] = (sub.sum()+1)/(len(sub)+2)
        scores['base_'+target] = f.side[te].map(base).to_numpy()
    a = pd.concat([f[te],y[te],sets['price'][['lead']][te],sets['start'][['eff']][te]],axis=1)
    a = a.assign(**scores)
    a['signal_ms'] = T+(a.i+1)*F
    a['regime'] = np.select([a.eff>=.30,a.eff<=-.30],['aligned','opposed'],'range')
    a['choice'] = a.side*((a.p30>=.5)&(a.p60>=.5))
    a['later'] = a.side*(a.p_second>=.5)
    a.loc[~a.valid,'lost'] = np.nan
    return a.reset_index(drop=True),pd.concat(weights,ignore_index=True)
