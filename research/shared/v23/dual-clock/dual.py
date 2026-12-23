"""Fit directional heads on historical data and freeze all test decisions before pricing."""
from pathlib import Path
import sys, subprocess, json
ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent/'frequency20'
sys.path.insert(0,str(BASE))
import select20 as base
from select20 import oi, read, pd, np, MIN, DAY, STEP, GZIP, day0, WINDOWS, PERIODS
from sklearn.linear_model import LogisticRegression
from scipy.special import expit
from concurrent.futures import ProcessPoolExecutor
FEATURES = oi.PRICE + ['last','outside','eff','cluster']
D = 288
CUT = 455*D


def check(*names):
    base.check('LOCK')
    for tag in ['INPUTS',*names]:
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],check=True,cwd=ROOT)


def candidates(b,m,v):
    h,l,c = np.rint(b[['high','low','close']].fillna(0).values.T*10000).astype('int64')
    j = oi.leg.samples(b,v)
    idx = j[:,None]-np.arange(1,13)
    top,bot = h[idx].max(1),l[idx].min(1)
    up,dn = h[j]>top,l[j]<bot
    far = np.where(up,h[j]-c[j-13],c[j-13]-l[j])
    ok = (up^dn)&(c[j-13]>0)&(500*far>=c[j-13])&v[j-13]&(h[j]>l[j])&(top>bot)
    inside = (c[j]>bot)&(c[j]<top)
    beyond = np.where(up,c[j]>top,c[j]<bot)
    rows = []
    for route,mask in [('C',beyond),('R',inside)]:
        prev = -6
        for i in np.flatnonzero(mask&ok):
            if j[i]-prev>=6:
                rows.append((i,route))
                prev = j[i]
    rows.sort()
    ids,route = map(np.array,zip(*rows))
    u = np.where(up[ids],1,-1)
    j = j[ids]
    level = np.where(u==1,top[ids],bot[ids])
    span = top[ids]-bot[ids]
    peak = np.where(u==1,h[j],l[j])
    price = c[j-1]
    q = pd.DataFrame(dict(t=b.t.values[j],j=j,route=route,side=np.where(route=='R',-u,u)))
    for k in [1,3,12]:
        q['r'+str(5*k)] = u*10000*(c[j]-c[j-k])/c[j-k]
    q['beyond'] = 10000*u*(peak-level)/price
    q['inside'] = 10000*u*(level-c[j])/price
    q['width'] = 10000*(h[j]-l[j])/price
    q['prior'] = 10000*span/price
    q['location'] = -u*(2*c[j]-h[j]-l[j])/(h[j]-l[j])
    vol = b.volume.values[j[:,None]-np.arange(12)]
    q['share'] = vol[:,0]/vol.sum(1)
    minutes = m[5*j[:,None]+np.arange(5)].astype(np.int64)
    highs = np.where(u[:,None]==1,minutes[:,:,1],-minutes[:,:,2])
    q['minute'] = 5-highs[:,::-1].argmax(1)
    close = minutes[:,:,3]
    assert (close[:,-1]==c[j]).all()
    q['last'] = 10000*u*(c[j]-close[:,-2])/close[:,-2]
    q['outside'] = (u[:,None]*(close-level[:,None])>0).mean(1)
    length = np.abs(np.diff(np.c_[price,close],axis=1)).sum(1)
    q['eff'] = u*(c[j]-price)/np.maximum(1,length)
    q['cluster'] = (4*u[:,None]*(level[:,None]-c[idx[ids]])<=span[:,None]).mean(1)
    assert np.isfinite(q[FEATURES]).all().all()
    return q


def train(x):
    z = x[FEATURES].values
    mu,sd = z.mean(0),z.std(0)
    sd[sd==0] = 1
    model = LogisticRegression(C=.01,max_iter=1000,tol=1e-10)
    model.fit(np.clip((z-mu)/sd,-5,5),x.hit)
    assert max(model.n_iter_)<1000 and len(x)>=150
    return dict(mean=mu.tolist(),sd=sd.tolist(),coef=model.coef_[0].tolist(),
                intercept=model.intercept_.item(),n=len(x),hits=int(x.hit.sum()),
                last=int(x.t.max()),cols=FEATURES)


def first(q,days,allow):
    cuts = np.full(len(q),np.inf)
    for side in [-1,1]:
        valid = q[(q.side==side)&allow]
        m = valid.groupby('day').score.max().reindex(days).fillna(-np.inf)
        lookup = pd.Series(base.rolling(m.values,33),index=days[90:])
        ix = valid.index[valid.day>=days[90]]
        cuts[ix] = lookup.loc[q.day.iloc[ix]].values
    selected = np.zeros(len(q),bool)
    used,last = set(),-30*MIN
    for i in np.flatnonzero(q.score.values>=cuts):
        key = (q.day.iat[i],q.side.iat[i])
        if key not in used and q.t.iat[i]>=last+30*MIN:
            selected[i] = True
            used.add(key)
            last = q.t.iat[i]
    return cuts,selected


def run_venue(venue):
    train_parts,parts = [],[]
    days = base.days()
    for y in [2022,2023,*WINDOWS]:
        b,m,v,_ = oi.market(venue,y)
        q = candidates(b,m,v).assign(venue=venue,year=y)
        q['day'] = (q.t-STEP)//DAY
        if y in (2022,2023):
            fit = q[(q.j+12<(CUT if y==2023 else len(b)))&v[q.j.values]]
            train_parts.append(oi.train_labels(fit,m))
            if y==2023:
                parts.append(q[(q.j>=CUT)&(q.day>=days[0])].copy())
        else:
            parts.append(q)
    tr = pd.concat(train_parts,ignore_index=True)
    assert set(tr.year)=={2022,2023} and {int(x.year.iat[0]) for x in parts}=={2023,*WINDOWS}
    a = pd.concat(parts,ignore_index=True)
    assert tr.t.max()+60*MIN<a.t.min() and a.t.is_unique and a.t.is_monotonic_increasing
    assert a.day.isin(days).all() and a.day.min()==days[0]
    a['score'] = np.nan
    models = {}
    for (route,side),g in a.groupby(['route','side']):
        h = train(tr[(tr.route==route)&(tr.side==side)])
        models[f'{route}{side}'] = h
        x = np.clip((g[FEATURES].values-h['mean'])/h['sd'],-5,5)
        a.loc[g.index,'score'] = expit(x@h['coef']+h['intercept'])
    assert a.score.between(0,1).all()
    for tag,mask in [('dual',a.score>0),('R',a.route=='R'),('C',a.route=='C')]:
        a[tag+'_cut'],a[tag] = first(a,days,mask)
        f = a[a[tag]]
        assert not f.duplicated(['day','side']).any() and f.t.diff().dropna().min()>=30*MIN
    return models,a.drop(columns=FEATURES)


def run(out):
    check()
    with ProcessPoolExecutor(2) as pool:
        pairs = list(pool.map(run_venue,['bn','okx']))
    a = pd.concat([f for h,f in pairs],ignore_index=True)
    out.mkdir(exist_ok=False)
    heads = dict(zip(['bn','okx'],[h for h,f in pairs]))
    (out/'heads.json').write_text(json.dumps(heads,sort_keys=True,allow_nan=False)+'\n')
    a.to_csv(out/'candidates.csv.gz',index=False,compression=GZIP)
    chosen = a[a.dual]
    chosen.to_csv(out/'alerts.csv',index=False)
    freq = a[a.year!=2023].groupby(['venue','year','route','side'])[['dual','R','C']].sum()
    freq.to_csv(out/'counts.csv')
    print(freq)
    print(chosen.groupby(['venue','year']).size())


if __name__=='__main__':
    run(Path(sys.argv[1]))
