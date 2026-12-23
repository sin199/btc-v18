"""Lock independent expiry classifiers and sparse directions. No test outcome filtering."""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import json
from scipy.special import expit

from spot import HERE,PARENT,STEP,Path,load,sha256,subprocess,sys,np,pd

REV = PARENT/'reversal'
sys.path.insert(0,str(REV))
import freeze as rev
from freeze import CASES,D,H,START,GZIP,read,fit,cap
from clocks_wave import tape,markets

RULES = ['hour','price','raw','response','stale']
DIMS = dict(price=15,raw=19,response=26)
SPOT = None


def verify(*stages):
    rev.check('ACTIONS','RESULTS')
    for tag in ['INPUTS',*stages]:
        subprocess.run(['sha256sum','-c','--quiet',tag+'.sha256'],cwd=HERE,check=True)


def get_market(k,y,spot):
    fn = markets.market if y==2026 else tape
    fut,minute,valid,qty,features = fn('bn',y)
    if k=='okx':
        b,minute,valid,features = rev.data(k,y)
    else:
        b = fut
    np.testing.assert_array_equal(b.t,fut.t)
    ext = spot.reindex(b.t.values).reset_index(drop=True)
    um = fut[['open','high','low','close']].copy()
    um['volume'],um['buy'] = qty[:,0],qty[:,1]
    um.loc[~np.isfinite(qty).all(axis=1),:] = np.nan
    return b,minute,valid,features,{'spot':ext,'perp':um}


def design(b,base,series,side,lag):
    u = -side
    push,flow,response = {},{},{}
    delayed = -u*(b.close/b.close.shift(lag)-1)
    for key,f in series.items():
        for name,n,last in [('late',3,lag),('prior',9,lag+3)]:
            end = f.close.shift(last)
            begin = f.open.shift(last+n-1)
            width = (f.high.rolling(n).max()-f.low.rolling(n).min()).shift(last)
            advance = ((end-begin)/width).where(width!=0,0.)
            push[key+'_'+name] = u*advance
            total = f.volume.rolling(n).sum().shift(last)
            qty = f.buy.rolling(n).sum().shift(last)
            flow[key+'_'+name+'_net'] = u*(2*qty/total-1)
        p,q = flow[key+'_late_net'],flow[key+'_prior_net']
        move,past = push[key+'_late'],push[key+'_prior']
        response[key+'_stall'] = p.clip(lower=0)*(1-move)
        response[key+'_decay'] = (p-q).clip(lower=0)*(past-move).clip(lower=0)
        response[key+'_giveback'] = p.clip(lower=0)*delayed.clip(lower=0)
    shared = np.minimum(flow['spot_late_net'],flow['perp_late_net']).clip(lower=0)
    response['both'] = shared*(1-(push['spot_late']+push['perp_late'])/2)
    result = pd.concat([base,pd.DataFrame({**push,**flow,**response})],axis=1)
    assert len(result.columns)==DIMS['response']
    return result


def forecast(h,x):
    z = np.clip((x-h['center'])/h['scale'],-5,5)
    if 'const' in h:
        return np.full(len(x),h['const'])
    return expit(z@h['coef']+h['bias'])


def train(x,train,cal,target):
    a = x[train]
    center,scale = a.mean(0),a.std(0)
    scale[scale==0] = 1.
    h = fit(np.clip((a-center)/scale,-5,5),target)
    h.update(center=center.tolist(),scale=scale.tolist())
    h['cut'] = float(np.quantile(forecast(h,x[cal]),.995))
    return h


def process(task):
    k,y,out = task
    b,m,v,x,data = get_market(k,y,SPOT)
    base,side = rev.features(b,x)
    frame = design(b,base,data,side,1)
    a,z = frame.values,design(b,base,data,side,2).values
    usable = np.isfinite(a).all(axis=1)&np.isfinite(z).all(axis=1)
    close = np.rint(b.close.values*1e4)
    span = np.rint(b.high*1e4).rolling(3).max()-np.rint(b.low*1e4).rolling(3).min()
    parts,meta = [],[]
    for d in range(275,len(b)//D,30):
        start,split,stop = (d-275)*D,(d-60)*D,d*D
        end = min(stop+30*D,len(b)-H)
        jj = np.arange(stop,end)
        test = jj[(side[jj]!=0)&usable[jj]]
        info = dict(venue=k,year=y,day=d,features=list(frame))
        calls = pd.DataFrame(dict(venue=k,year=y,day=d,j=test,t=b.t.values[test],side=side[test]))
        size45 = abs(close[test-3]-close[test-12])*10000
        calls['size45'] = (size45>=50*close[test-12]).astype(int)+(size45>=100*close[test-12]).astype(int)
        calls['wide15'] = (span.values[test]*10000>=15*close[test]).astype(int)
        calls['stall'] = ((frame.spot_late_net>0)&(frame.perp_late_net>0)&
                         (frame.spot_late<=0)&(frame.perp_late<=0)).values[test]
        scores = np.full((len(test),len(RULES)),np.nan)
        take = np.zeros_like(scores,dtype=bool)
        for s in [1,-1]:
            c = np.flatnonzero((side==s)&usable)
            training = c[(c>=start)&(c+H<split)]
            training = training[v[training]]
            cal = c[(c>=split)&(c+H<stop)]
            assert (training+H<split).all() and (cal+H<stop).all()
            idx = (training+1)*5
            truth = (s*(m[idx+59,3].astype(np.int64)-m[idx+2,0].astype(np.int64))>0)
            mask = side[test]==s
            candidates = test[mask]
            h = dict(n=len(training),cal=len(cal),right=int(sum(truth)),active=len(training)>=100 and len(cal)>=50,
                     digest=sha256(np.c_[training,truth].astype('<i4').tobytes()).hexdigest())
            if h['active']:
                h['hour'] = float(np.quantile(a[cal,0],.995))
                scores[mask,0] = a[candidates,0]
                cut = [h['hour']]
                for col,(rule,width) in enumerate(DIMS.items(),1):
                    h[rule] = train(a[:,:width],training,cal,truth)
                    scores[mask,col] = forecast(h[rule],a[candidates,:width])
                    cut.append(h[rule]['cut'])
                scores[mask,-1] = forecast(h['response'],z[candidates])
                cut.append(cut[-1])
                take[mask] = scores[mask]>=cut
            info[str(s)] = h
            meta.append(dict(venue=k,year=y,day=d,side=s,n=h['n'],cal=h['cal'],active=h['active'],
                         all_candidates=int(sum(side[jj]==s)),eligible=int(sum(mask)),
                         **dict(zip(RULES,take[mask].sum(0),strict=True))))
        for col,rule in enumerate(RULES):
            calls[rule+'_raw'] = take[:,col]
            calls[rule+'_score'] = scores[:,col]
        parts.append(calls)
        (out/'models'/f'{k}-{y}-{d}.json').write_text(json.dumps(info,allow_nan=False,sort_keys=True)+'\n')
    f = pd.concat(parts,ignore_index=True)
    for rule in RULES:
        f[rule] = cap(f,y,rule)
    print(k,y,len(f),[int(sum(f[r]=='sent')) for r in RULES],flush=True)
    return f,meta


def run(cache,out):
    global SPOT
    verify()
    SPOT = load(cache)
    (out/'models').mkdir(parents=True,exist_ok=False)
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as pool:
        frames,logs = zip(*pool.map(process,[(k,y,out) for k,y in CASES]))
    all_f = pd.concat(frames,ignore_index=True)
    assert not all_f.duplicated(['venue','t']).any()
    basic = ['venue','year','day','j','t','side','size45','wide15','stall']
    all_f[basic].to_csv(out/'pool.csv.gz',index=False,compression=GZIP)
    all_f[all_f[[r+'_raw' for r in RULES]].any(axis=1)].to_csv(out/'calls.csv.gz',index=False,compression=GZIP)
    pd.DataFrame([row for batch in logs for row in batch]).to_csv(out/'blocks.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
