"""Fit a soft mixture of conditional direction models. Test paths never select forecasts."""
import sys,json,subprocess
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
HERE = Path(__file__).resolve().parent
RISK = HERE.parent/'approach-risk'
sys.path.insert(0,str(RISK))
import freeze_risk as risk
from freeze_risk import np,pd,old,source,read,FIRST,REV,MARKETS,GZIP,STEP

D = 288
MIN = 60000
FIELDS = ['r5','r15','r60','r240','rv','share','loc60','loc240']
FLOW = ['spot','spot_change','perp','perp_change']
X = FIELDS+FLOW
Z = FIELDS+['lag_'+c for c in FLOW]
METHODS = ['away','guard','direct','mix','slow','strict']


def check(*stages):
    risk.pin('FORECAST')
    for tag in ['INPUTS',*stages]:
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],cwd=HERE,check=True)


def features(k,y,b,external,j,u):
    close = b.close.to_numpy()
    high,low,volume = b.high.values,b.low.values,b.volume.values
    f = pd.DataFrame(dict(venue=k,year=y,j=j,t=b.t.values[j],u=u,day=j//D))
    for n in [1,3,12,48]:
        f['r'+str(n*5)] = u*10000*(close[j]/close[j-n]-1)
    ix = j[:,None]-np.arange(12)
    f['rv'] = 10000*np.linalg.norm(close[ix]/close[ix-1]-1,axis=1)
    f['share'] = volume[ix[:,:3]].sum(1)/volume[ix].sum(1)
    for n in [12,48]:
        times = j[:,None]-np.arange(n)
        h,l = high[times].max(1),low[times].min(1)
        f['loc'+str(n*5)] = u*np.divide(2*close[j]-h-l,h-l,out=np.zeros(len(j)),where=h>l)
    for name in ['spot','perp']:
        for lag,prefix in [(1,''),(2,'lag_')]:
            f[prefix+name],f[prefix+name+'_change'] = risk.pressure(external[name],j,u,lag)
    f['usable'] = np.isfinite(f[X+Z[8:]]).all(1)
    return f


def training(k,y,b,m,v,x,external):
    stop = D*(635 if y==2022 else 455)
    start = D*275
    close = np.rint(b.close.to_numpy()*10000)
    j = np.arange(start+2,stop-12,3)
    adequate = abs(close[j-1]-close[j-12])*10000 >= 15*close[j-12]
    j = j[adequate & np.isfinite(x.values[j]).all(1) & v[j]]
    u = np.sign(close[j-1]-close[j-12]).astype(int)
    a = features(k,y,b,external,j,u)
    e = old.training_events(m[:5*stop],v,stop)
    e = e[e.j>=start]
    head = old.cluster(e,30)
    valid = ((head-(e.j.values+1)*STEP)>=12*MIN)&(e.second.values==e.side.values)
    a['event'] = e[valid].set_index('j').side.reindex(j,fill_value=0).to_numpy()
    a['sign'] = np.sign(m[5*j+64,3].astype('int64')-m[5*j+7,0]).astype(int)
    assert (a.t%900000==0).all() and a.t.max()+60*MIN<=b.t.iat[stop-1]
    return a[a.usable].copy()


def build(case):
    k,y = case
    b,m,v,x,ext = source.get_market(k,y,SPOT)
    fit = training(k,y,b,m,v,x,ext) if y<=2023 else None
    alerts = read(FIRST/'locked/alerts.csv.gz')
    q = alerts[(alerts.venue==k)&(alerts.year==y)&(alerts.line=='prior')]
    test = None
    if y>=2023:
        if y==2023:
            q = q[(q.j>=455*D)&(q.j+12<635*D)]
        j,u = q.j.values,q.u.values
        close = np.rint(b.close.to_numpy()*10000)
        assert (u*(close[j-1]-close[j-12])*10000>=15*close[j-12]).all()
        np.testing.assert_array_equal(q.t,b.t.values[j])
        test = features(k,y,b,ext,j,u)
        test['usable'] &= np.isfinite(x.values[j]).all(1)
    print(k,y,'training',0 if fit is None else len(fit),'other',0 if test is None else len(test),flush=True)
    return fit,test


def predict(q,model,slow=False):
    x = q[Z if slow else X].to_numpy()
    z = np.clip((x-model['center'])/model['scale'],-5,5)
    p = {key:risk.prob(g,z) for key,g in model['heads'].items()}
    for s in ['up','down']:
        p['mix_'+s] = p['launch']*p['launch_'+s]+(1-p['launch'])*p['rest_'+s]
    return p


def fit_block(t,c):
    assert t.t.max()+3600000<c.t.min()
    launch = t.event.ne(0).values
    h = dict(n=len(t),events=int(launch.sum()),cal=len(c),maturity=int(t.t.max()+3600000),
             cal_first=int(c.t.min()),cal_last=int(c.t.max()),columns=X)
    h['active'] = bool(len(t)>=500 and min(launch.sum(),(~launch).sum())>=50 and len(c)>=8)
    if not h['active']:
        return h
    x = t[X].values
    avg,sd = x.mean(0),x.std(0)
    sd[sd==0] = 1.
    z = np.clip((x-avg)/sd,-5,5)
    heads = {'launch':old.fit(z,launch)}
    for name,use in [('direct',np.ones(len(t),bool)),('launch',launch),('rest',~launch)]:
        for key,y in [('up',1),('down',-1)]:
            heads[name+'_'+key] = old.fit(z[use],t.sign.values[use]==y)
    h.update(center=avg.tolist(),scale=sd.tolist(),heads=heads)
    p = predict(c,h)
    h['cuts'] = {key:float(np.median(np.maximum(p[key+'_up'],p[key+'_down']))) for key in ['direct','mix']}
    return h


def choose(q,h):
    a = q.copy()
    for key in ['mix','direct','slow','strict','raw_direct']:
        a[key] = 0
    if not h['active']:
        return a
    assert h['cal_last']+3600000<a.t.min()
    p = predict(q,h)
    slow = predict(q,h,True)
    for key in p:
        a['p_'+key] = p[key]
    for name,source_scores in [('mix',p),('direct',p),('slow',slow),('strict',p),('raw_direct',p)]:
        rule = 'direct' if name in ['direct','raw_direct'] else 'mix'
        top,bottom = source_scores[rule+'_up'],source_scores[rule+'_down']
        cutoff = h['cuts'][rule] if name!='raw_direct' else 0
        if name=='strict':
            cutoff = max(.7,cutoff)
        best = np.maximum(top,bottom)
        a['score_'+name] = best
        a[name] = np.where(a.usable&(best>=cutoff),np.sign(top-bottom),0).astype(int)
    return a


def run(cache,out):
    global SPOT
    check()
    SPOT = source.load(cache)
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as pool:
        pieces = list(pool.map(build,MARKETS))
    train = pd.concat([t for t,q in pieces if t is not None],ignore_index=True)
    others = pd.concat([q for t,q in pieces if q is not None],ignore_index=True)
    cal = others[others.year==2023].copy()
    test = others[others.year>=2024].copy()
    assert train.t.max()+3600000<cal.t.min()<=cal.t.max()<test.t.min()-3600000
    assert not {'event','sign'}&set(others)
    fits,forecasts = {},[]
    for (k,u),q in test.groupby(['venue','u']):
        def subset(a):
            return a[(a.venue==k)&(a.u==u)&a.usable]
        model = fit_block(subset(train),subset(cal))
        fits[f'{k}_{u}'] = model
        forecasts.append(choose(q,model))
    a = pd.concat(forecasts).sort_index()
    prev = read(RISK/'locked/predictions.csv.gz')
    pd.testing.assert_frame_equal(a[['venue','t','u']].reset_index(drop=True),prev[['venue','t','u']])
    a['away'] = -a.u
    a['guard'] = np.where(prev.guard,-a.u,0)
    assert not a.duplicated(['venue','t']).any()
    out.mkdir(exist_ok=False)
    (out/'models.json').write_text(json.dumps(fits,allow_nan=False,sort_keys=True)+'\n')
    for file,df in [('calibration',cal),('calls',a)]:
        df.to_csv(out/(file+'.csv.gz'),index=False,compression=GZIP)
    train[['venue','year','j','t','u','event','sign']].to_csv(out/'training.csv.gz',index=False,compression=GZIP)
    a.groupby(['venue','year'])[METHODS].agg(lambda col:int(sum(col!=0))).to_csv(out/'counts.csv')
    print((out/'counts.csv').read_text(),flush=True)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
