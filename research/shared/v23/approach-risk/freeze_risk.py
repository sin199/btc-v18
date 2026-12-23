"""Train only on mature 2022/23 batches. Lock complete forecasts and the 60s receipt check."""
from pathlib import Path
import json
import sys
import subprocess
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from scipy.special import expit

HERE = Path(__file__).resolve().parent
FIRST = HERE.parent/'first-approach'
FLOW = HERE.parent/'flow-response'
sys.path[:0] = [str(FIRST),str(FLOW)]
import forecast_response as source
import decide
from decide import np,pd,read,REV,old,STEP,CASES,GZIP
MARKETS = [(k,y) for k,y in CASES if y>=2022]
ENV = ['r4','r1','rv','share','gap']
FLOW_COLS = ['spot','spot_change','perp','perp_change']
FULL = ENV+FLOW_COLS
LAG = ENV+['slow_'+col for col in FLOW_COLS]
MODELS = ['quiet','regime','direction','guard','stale']
RULES = ['base',*MODELS,'receipt']


def pin(*tags):
    decide.check('DECISIONS')
    for tag in ['INPUTS',*tags]:
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],cwd=HERE,check=True)


def pressure(flow,j,orientation,lag):
    def net(offset,width):
        times = j[:,None]-offset-np.arange(width)
        volume = flow.volume.values[times].sum(axis=1)
        buy = flow.buy.values[times].sum(axis=1)
        return np.where(volume>0,orientation*(2*buy/volume-1),np.nan)
    last = net(lag,3)
    return last,last-net(lag+3,9)


def inputs(q,b,series):
    j = q.j.to_numpy()
    u = q.u.to_numpy()
    np.testing.assert_array_equal(q.t,b.t.values[j])
    p = b.close.to_numpy()
    v = b.volume.to_numpy()
    times = j[:,None]-np.arange(12)
    changes = 1.e4*(p[times]/p[times-1]-1)
    a = q.rename(columns={'side':'previous'}).copy()
    a['side'] = -u
    a['r4'] = u*1.e4*(p[j]/p[j-48]-1)
    a['r1'] = u*1.e4*(p[j]/p[j-12]-1)
    a['rv'] = np.linalg.norm(changes,axis=1)
    a['share'] = v[times[:,:3]].sum(1)/v[times].sum(1)
    a['gap'] = u*1.e4*(1-p[j]*20000/a.level2)
    for key in ['spot','perp']:
        for lag,prefix in [(1,''),(2,'slow_')]:
            a[prefix+key],a[prefix+key+'_change'] = pressure(series[key],j,u,lag)
    a['eligible'] = np.isfinite(a[FULL+LAG[5:]]).all(axis=1)
    return a


def first_minute(m,j,u,level):
    o,h,l,c = m[5*(j+1)].astype('int64').T
    usable = (l>0)&(h>=np.maximum(o,c))&(l<=np.minimum(o,c))
    touched = u*(level-2*np.where(u>0,h,l))<=0
    return np.where(~usable,'bad',np.where(touched,'hit','clear'))


def build(case):
    k,y = case
    b,m,v,_,external = source.get_market(k,y,SPOT)
    q = read(FIRST/'locked/alerts.csv.gz')
    q = q[(q.venue==k)&(q.year==y)&(q.line=='prior')].reset_index(drop=True)
    a = inputs(q,b,external)
    j = a.j.values
    if y<=2023:
        idx = 5*(j+1)
        entry = m[idx+2,0].astype('int64')
        move = a.side.values*(m[idx+59,3].astype('int64')-entry)
        a['known'] = v[j]
        a['right'] = v[j]&(move>0)
        a['large'] = v[j]&(200*move<=-entry)
    else:
        # No access to future completeness or outcomes. Only for the secondary receipt variant.
        a['first_minute'] = first_minute(m,j,a.u.values,a.level2.values)
    print(k,y,len(a),sum(a.eligible),flush=True)
    return a


def prob(h,z):
    if 'const' in h:
        return np.full(len(z),h['const'])
    return expit(z@h['coef']+h['bias'])


def scores(a,h,slow=False):
    z = np.clip((a[LAG if slow else FULL].values-h['mean'])/h['scale'],-5,5)
    return np.column_stack([prob(h['regime'],z[:,:5]),prob(h['direction'],z),prob(h['loss'],z)])


def train(a):
    h = dict(n=len(a),active=len(a)>=40,correct=int(a.right.sum()),large=int(a.large.sum()),
             maturity=int(a.t.max())+3600000 if len(a) else None)
    if h['active']:
        x = a[FULL].values
        mu,sd = x.mean(0),x.std(0)
        sd[sd==0] = 1
        h.update(mean=mu.tolist(),scale=sd.tolist())
        z = np.clip((x-mu)/sd,-5,5)
        for name,width,target in [('regime',5,a.right),('direction',9,a.right),('loss',9,a.large)]:
            h[name] = old.fit(z[:,:width],target.values)
        env,direction,loss = scores(a,h).T
        h['cuts'] = {rule:float(np.median(value)) for rule,value in
                     [('quiet',-a.rv),('regime',env),('direction',direction),('guard',direction-loss)]}
    return h


def forecast(test,h):
    a = test.copy()
    a['base'] = True
    for rule in MODELS:
        a[rule] = False
    if h['active']:
        assert h['maturity']<a.t.min()
        a['s_regime'],a['s_direction'],a['s_loss'] = scores(a,h).T
        _,slow,loss = scores(a,h,True).T
        a['s_quiet'] = -a.rv
        a['s_guard'] = a.s_direction-a.s_loss
        a['s_stale'] = slow-loss
        for name in MODELS:
            cutoff = h['cuts']['guard' if name=='stale' else name]
            a[name] = a.eligible & a['s_'+name].ge(cutoff)
    a['receipt'] = a.guard&a.first_minute.eq('clear')
    return a


def main(cache,out):
    global SPOT
    pin()
    SPOT = source.load(cache)
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as workers:
        cases = list(workers.map(build,MARKETS))
    training = pd.concat([a for a in cases if 'known' in a],ignore_index=True)
    test = pd.concat([a for a in cases if 'known' not in a],ignore_index=True)
    assert training.year.max()==2023 and test.year.min()==2024
    assert training.t.max()+3600000<test.t.min()
    assert set(['right','known','large']).isdisjoint(test)
    models,locked = {},[]
    for (k,s),q in test.groupby(['venue','side']):
        a = training[(training.venue==k)&(training.side==s)&training.eligible&training.known]
        h = train(a)
        models[f'{k}_{s}'] = h
        locked.append(forecast(q,h))
    f = pd.concat(locked).sort_index()
    assert f.index.equals(test.index) and not f.duplicated(['venue','t']).any()
    out.mkdir(exist_ok=False)
    (out/'models.json').write_text(json.dumps(models,allow_nan=False,sort_keys=True)+'\n')
    training.to_csv(out/'training.csv.gz',index=False,compression=GZIP)
    f.to_csv(out/'predictions.csv.gz',index=False,compression=GZIP)
    counts = f.groupby(['venue','year','side'])[RULES].sum()
    counts.to_csv(out/'counts.csv')
    print(counts)


if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]))
