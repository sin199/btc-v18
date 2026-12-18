"""Build V19 from frozen W08 evidence and the dated V18 Price feature bank."""
import argparse
from contextlib import chdir
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
WEB = R.parent/'web'
W08 = HERE.parent/'w08-onset'
sys.path.insert(0,str(W08))
import onset
from simulate import np,pd,T,N,D,load,factors,fit,makepaths,native,LogisticRegression
from delivery import windows,rematch

F = 300000
VENUES = ['bn','okx']


def dump(path,data):
    path.write_text(json.dumps(data,separators=(',',':'),allow_nan=False,ensure_ascii=False))


def get(name):
    return pd.read_csv(W08/name,float_precision='round_trip')


def split(valid,d):
    ix = np.arange(len(valid))
    train = ix[valid&(ix>=(d-90)*D)&(ix+12<(d-30)*D)]
    cal = ix[valid&(ix>=(d-30)*D)&(ix+12<d*D)]
    ids = np.sort(np.random.default_rng(181500+d).choice(train,1024,replace=False))
    assert train[-1]+12<cal[0] and cal[-1]+12<d*D
    return train,cal,ids


def parameters(b,features,k,normal,early):
    sigma,x,_,valid = features
    train,cal,ids = split(valid,365)
    path = WEB/(k+'.json')
    model = json.loads(path.read_text())
    assert model['kind']=='V18-R15' and model['venue']==k and model['start']==T+N*F
    assert model['expires']==model['start']+30*D*F
    past,vol,bank = makepaths(b,sigma,ids,cal)
    np.testing.assert_allclose(model['bank'],bank,rtol=1e-13,atol=1e-14)
    prob = fit(x,train,cal,b)
    spec = model['price']
    logit = np.clip(x[cal]/spec['rms'],-5,5)@spec['w']
    np.testing.assert_allclose(prob,1/(1+np.exp(-logit)),rtol=1e-12,atol=1e-12)
    def score(folder):
        with chdir(folder):
            counts = native(past,vol,bank)
        scores = (counts[:,:2]+(2*prob[:,None]-1)*counts[:,2:])/2048
        return np.sign(scores[:,0]-scores[:,1]),scores.max(1)
    side,price = score(normal)
    np.testing.assert_allclose(np.quantile(price,.98),spec['cut'],atol=1e-12)
    budget = len(onset.fire(cal,side,price,spec['cut']))
    direction,score19 = score(early)
    assert (score19<=price+1e-14).all()
    cut,n = onset.calibrate(cal,direction,score19,budget)
    return dict(venue=k,kind='V19-W08',start=model['start'],expires=model['expires'],
        source=sha256(path.read_bytes()).hexdigest(),cut=float(cut),priceCut=spec['cut'],
        lastTrain=int(train[-1]+12),firstCal=int(cal[0]),lastCal=int(cal[-1]+12),
        samples=len(cal),budget=budget,selected=n)


def archive(k,b,scores):
    grid = scores[(scores.venue==k)&~scores.cal].sort_values('i')
    assert grid.i.is_unique
    calls = get('results/Onset.csv')
    raw = list(windows(b))
    out = {}
    for rule,method,prefix in [('Onset','Candidate',''),('Price','Price','price_')]:
        sent = onset.fire(grid.i.values,grid[prefix+'side'].values,grid[prefix+'score'].values,
                          grid[prefix+'cut'].values)
        if rule=='Onset':
            np.testing.assert_array_equal([(b[j,0]+F,s) for j,s in sent.items()],calls.loc[calls.venue==k,['t','s']])
        matched = rematch(raw,sent)
        logged = get('results/Onset/events.csv')
        logged = logged[(logged.venue==k)&(logged.method==method)]
        np.testing.assert_allclose(matched.to_numpy(),logged[matched.columns].to_numpy(),equal_nan=True)
        index = grid.set_index('i')
        events,rows = [],[]
        for (e,s,first,slots),hit in zip(raw,matched.itertuples(),strict=True):
            choices = index.reindex(slots).dropna(subset=[prefix+'side'])
            ready = choices[(choices[prefix+'score']>=choices[prefix+'cut'])&(choices[prefix+'side']!=0)]
            same = set(ready[ready[prefix+'side']==s].index)
            found = None if pd.isna(hit.i) else int(hit.i)
            reason = ('hit' if found is not None else 'none' if not slots else
                      'missing' if choices.empty else 'below' if ready.empty else 'opposite' if not same
                      else 'cooldown' if not same.intersection(sent) else 'used')
            events.append([int(e),int(s),int(first),found,reason,b[e-12,4],b[e,4]])
        for i,s in sent.items():
            rows.append([int(i),int(s),b[i,4],b[i+12,4],b[i+1:i+4,1].tolist(),
                         float(index.loc[i,prefix+'score']),float(index.loc[i,prefix+'cut'])])
        prior = get('earlier/summary.csv')
        prior = prior[(prior.k==k)&(prior.policy==rule)&(prior.seg==0)]
        out[rule] = dict(rows=rows,events=events,
            prior=prior[['side','sent','events','hits','early','accuracy','net_bp']].values.tolist())
    return out


def validate_fixtures(k,b,feat,scores,dest):
    # Reconstruct three out-of-sample estimators for the actual browser code.
    v,x,_,valid = feat
    grid = scores[(scores.venue==k)&~scores.cal].sort_values('i')
    models = {}
    for d in [275,305,335]:
        tr,_,ids = split(valid,d)
        rms = np.maximum(1e-10,np.sqrt(np.mean(x[tr]**2,axis=0)))
        sign = np.sign(b[tr+12,4]-b[tr+2,1])
        a = np.clip(x[tr]/rms,-5,5)
        zeros = sign==0
        rows = np.vstack([a,-a,a[zeros],-a[zeros]])
        y = np.r_[sign>=0,sign<0,np.zeros(sum(zeros)),np.ones(sum(zeros))].astype(int)
        w = np.where(zeros,.25,.5)
        reg = LogisticRegression(C=.001,fit_intercept=False,max_iter=500,tol=1e-9,random_state=1815)
        reg.fit(rows,y,sample_weight=np.r_[w,w,w[zeros],w[zeros]])
        part = grid[grid.seg==d]
        models[d] = dict(price=dict(w=reg.coef_[0].tolist(),rms=rms.tolist()),
                         bank=makepaths(b,v,ids,np.array([d*D]))[2].tolist(),cut=float(part.cut.unique().item()))
    begin = 274*D
    bars = np.delete(b[:, :10],7,axis=1) if k=='bn' else b
    targets = grid[['i','seg','up','down']].to_numpy()
    dump(dest/f'{k}.json',dict(begin=begin,bars=bars[begin:].tolist(),models=models,
         expected=np.column_stack([targets,x[grid.i,-2:]]).tolist()))


def build(out,fixtures):
    if not __debug__:
        raise RuntimeError('Assertions required')
    for cwd,manifest in [(R,'CHECKSUMS'),(W08,'INPUTS.sha256'),(W08,'SHA256SUMS')]:
        subprocess.run(['sha256sum','--quiet','-c',manifest],cwd=cwd,check=True)
    if fixtures:
        fixtures.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=True)
    scores = get('results/scores.csv.gz')
    models,history = {},{}
    with tempfile.TemporaryDirectory() as tmp:
        normal = Path(tmp)
        early = normal/'w08'
        early.mkdir()
        onset.build(early)
        subprocess.run(['g++','-O3','-std=c++17','-shared','-fPIC',str(R/'paths.cpp'),
                        '-o',str(normal/'calc.so')],check=True)
        for k in VENUES:
            with chdir(R):
                b = load(k)
                feat = factors(b,k)
            models[k] = parameters(b,feat,k,normal,early)
            print(models[k],flush=True)
            history[k] = archive(k,b,scores)
            if fixtures:
                validate_fixtures(k,b,feat,scores,fixtures)
    dump(out/'models.json',models)
    dump(out/'history.json',history)
    for name in ('app.mjs','onset.mjs','journal.mjs','tracking.mjs','review.mjs','index.html','v19.css'):
        shutil.copyfile(HERE/name,out/name)
    backup = out/'v18'
    backup.mkdir(exist_ok=True)
    for name in ('index.html','app.mjs','chart.mjs','market.mjs','history.mjs','review.mjs',
                 'engine.mjs','style.css','bn.json','okx.json','archive.json','review.json',
                 'records.xlsx','report.pdf'):
        shutil.copyfile(WEB/name,backup/name)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--fixtures',type=Path)
    args = p.parse_args()
    build(args.output.resolve(),args.fixtures)
