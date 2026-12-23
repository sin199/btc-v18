"""Fit on mature historical windows, then freeze forecasts with one extra completed minute."""
from pathlib import Path
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

HERE = Path(__file__).resolve().parent
MIX = HERE.parent/'launch-mix'
sys.path.insert(0,str(MIX))
import lock_mix as base
from lock_mix import FIRST,REV,old,read,np,pd,GZIP,MARKETS,source,X,risk

ADDED = ['step_bp','step_scaled','break_close','overshoot','pullback','position']
COLS = X+ADDED
CUTS = [50,75,90]
RULES = ['away','toward','hour','minute','edge','direct','react','mix','direct50','react50','direct90','react90']


def pin(*stages):
    base.check('FORECAST','RESULTS')
    for tag in ['INPUTS',*stages]:
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],cwd=HERE,check=True)


def clocks(k,y):
    raw = read(FIRST/'locked/decisions.csv.gz')
    group = raw[(raw.venue==k)&(raw.year==y)&(raw.line=='prior')]
    primary = group[group.state=='sent'].copy()
    if y==2023:
        primary = primary[(primary.j>=455*288)&(primary.j+12<635*288)]
    primary['clock'] = 'original'
    if y==2023:
        return primary
    keep = []
    last = -288
    for r in group[group.reason=='mixed'].sort_values('j').itertuples():
        if r.j-last<12 or last//288==r.day:
            continue
        last = r.j
        if y<2026 and any(endpoint*288-12<=last<endpoint*288 for endpoint in [365,455]):
            continue
        keep.append(r.Index)
    extra = group.loc[keep].copy()
    extra['clock'] = 'mixed'
    return pd.concat([primary,extra]).sort_values('t')


def minute(high,low,close,bar,u):
    o,h,l,p = bar.astype('int64').T
    near = np.where(u>0,h,l)
    edge = np.where(u>0,high,low)
    diff = u*(p-close)
    def ratio(a,b):
        return np.divide(a,b,out=np.zeros(len(a)),where=b>0)
    width = high-low
    out = pd.DataFrame(dict(
        step_bp=ratio(10000*diff,close),step_scaled=ratio(diff,width),
        break_close=ratio(u*(p-edge),width),overshoot=ratio(np.maximum(u*(near-edge),0),width),
        pullback=ratio(u*(near-p),width),position=ratio(u*(2*p-h-l),h-l)))
    out['valid1'] = (l>0)&(l<=np.minimum(o,p))&(h>=np.maximum(o,p))
    out['m_high'],out['m_low'],out['m_close'] = h,l,p
    out['extreme'] = edge
    out['signal'] = close
    return out


def one(case):
    k,y = case
    b,m,_,x,external = source.get_market(k,y,SPOT)
    def build(rows):
        j,u = rows.j.values,rows.u.values
        np.testing.assert_array_equal(b.t.values[j],rows.t.values)
        a = base.features(k,y,b,external,j,u)
        a['usable'] &= np.isfinite(x.values[j]).all(1)
        hi,lo,c = np.rint(b[['high','low','close']].values[j].T*10000).astype('int64')
        z = minute(hi,lo,c,m[5*(j+1)],u)
        return pd.concat([a,z],axis=1)
    train,live = None,None
    if y<=2023:
        t = read(MIX/'locked/training.csv.gz')
        t = t[(t.year==y)&(t.venue==k)]
        train = build(t)
        train['sign'] = t.sign.to_numpy()
        assert train.valid1.all() and train.usable.all()
    if y>=2023:
        q = clocks(k,y)
        live = build(q)
        for col in ['clock','level2','reason','hour']:
            live[col] = q[col].to_numpy()
        live['minute_end'] = live.t+60000
        live['expires'] = live.t+90000
        first = np.where(live.u>0,live.m_high,live.m_low)
        live['touched'] = live.valid1&(live.u*(2*first-live.level2)>=0)
    return train,live


def fit(t):
    x = t[COLS].to_numpy()
    center,sd = x.mean(0),x.std(0)
    sd[sd==0] = 1
    z = np.clip((x-center)/sd,-5,5)
    return dict(columns=COLS,n=len(t),mature=int(t.t.max()+3600000),center=center.tolist(),sd=sd.tolist(),
                up=old.fit(z,t.sign.values==1),down=old.fit(z,t.sign.values==-1))


def predict(q,h,prior):
    z = np.clip((q[COLS].to_numpy()-h['center'])/h['sd'],-5,5)
    p = base.predict(q,prior)
    a = q.copy()
    for tag in ['direct','react','mix']:
        def score(side):
            return risk.prob(h[side],z) if tag=='react' else p[tag+'_'+side]
        up,dn = score('up'),score('down')
        best = np.maximum(up,dn)
        a[tag+'_up'],a[tag+'_down'] = up,dn
        a[tag+'_score'] = best
        ok = q.usable&(q.valid1 if tag=='react' else True)
        a['raw_'+tag] = np.where(ok,np.sign(up-dn),0).astype(int)
    return a


def decisions(t,c,q,prior):
    h = fit(t)
    assert h['mature']<c.t.min() and c.t.max()+3600000<q.t.min()
    cal = predict(c,h,prior)
    a = predict(q,h,prior)
    h['cal_n'] = len(c)
    h['cuts'] = {}
    for tag in ['direct','react','mix']:
        ok = cal.usable&(cal.valid1 if tag=='react' else True)
        for qt in ([75] if tag=='mix' else CUTS):
            name = tag if qt==75 else tag+str(qt)
            if ok.sum()<8:
                h['cuts'][name] = None
                a[name] = 0
                continue
            cut = float(np.quantile(cal.loc[ok,tag+'_score'],qt/100))
            h['cuts'][name] = cut
            a[name] = np.where(a[tag+'_score']>=cut,a['raw_'+tag],0)
    a['away'],a['toward'] = -a.u,a.u
    a['edge'] = np.where(a.valid1,np.where(a.u*(a.m_close-a.extreme)>0,a.u,-a.u),0)
    a['minute'] = np.where(a.valid1,np.where(a.m_close==a.signal,-a.u,np.sign(a.m_close-a.signal)),0)
    return h,cal,a


def run(cache,out):
    global SPOT
    pin()
    SPOT = source.load(cache)
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as pool:
        tasks = list(pool.map(one,MARKETS))
    train = pd.concat([t for t,_ in tasks if t is not None],ignore_index=True)
    live = pd.concat([q for _,q in tasks if q is not None],ignore_index=True)
    assert len(train)==52800 and not live.duplicated(['venue','t']).any()
    assert not {'sign','event','complete','net','side'}&set(live)
    cal = live[live.year==2023]
    sample = live[live.year>=2024]
    assert train.t.max()+3600000<cal.t.min() and cal.t.max()+3600000<sample.t.min()
    prior = json.loads((MIX/'locked/models.json').read_text())
    models,pairs,forecasts = {},[],[]
    for (k,u),q in sample.groupby(['venue','u']):
        def group(f):
            return f[(f.venue==k)&(f.u==u)]
        key = f'{k}_{u}'
        h,c,a = decisions(group(train),group(cal),q,prior[key])
        models[key] = h
        forecasts.append(a)
        pairs.append(c)
    calls = pd.concat(forecasts).sort_index()
    previous = read(MIX/'locked/calls.csv.gz')
    orig = calls[calls.clock=='original']
    for current,old_col in [('t','t'),('u','u'),('direct50','direct'),('direct_score','score_direct'),('mix_score','score_mix')]:
        np.testing.assert_allclose(orig[current],previous[old_col],atol=1e-12,rtol=0)
    out.mkdir(exist_ok=False)
    (out/'models.json').write_text(json.dumps(models,sort_keys=True,allow_nan=False)+'\n')
    pd.concat(pairs).sort_index().to_csv(out/'cal.csv.gz',index=False,compression=GZIP)
    calls.to_csv(out/'calls.csv.gz',index=False,compression=GZIP)
    counts = calls.groupby(['venue','year','clock'])[RULES].agg(lambda x:x.ne(0).sum())
    counts.to_csv(out/'counts.csv')
    print(counts.to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
