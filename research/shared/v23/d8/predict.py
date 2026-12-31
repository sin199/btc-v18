"""D8: same-call directional repair, alternative R and independent M guard.

This stage writes no evaluation endpoints. All inference gets closed bars only.
"""
from pathlib import Path
import argparse
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
INCIDENT = HERE.parent/'supervised'/'diagnosis-1231'
sys.path.insert(0, str(HERE.parent/'d6'))
import evaluate as ev
import local
import check_g2
from core import D, STEP, TRAIN, CAL, END, H, archive, save, digest, validate
from guard import guard
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression


def fit_base(venue, n):
    if n == END:
        return ev.d1.load(venue), ev.d6.load(venue), local.load(venue)
    if n == CAL:
        return (*ev.fit_prefix(venue), local.fit(archive(venue, n), venue))
    assert n == TRAIN
    b = archive(venue, n)
    f = ev.features(b)
    heads = []
    for h in ev.d1.HORIZONS:
        idx, y = ev.d1.targets(b.close.to_numpy(), h)
        assert idx[-1] + h//5 < n
        x = f.to_numpy()[idx]
        heads.append([ev.fit_head(kind, x, y, x[::37]) for kind in ev.d1.FAMILIES])
    return dict(heads=heads, features=list(f)), ev.d6.fit(b, venue), local.fit(b, venue)


def tape_for(venue, period):
    if period == '90d':
        return archive(venue, END), CAL
    if period == 'dec':
        return ev.extension(venue), D
    assert period == 'incident'
    path = INCIDENT / (venue+'.json')
    assert digest(path) == {'bn':'9e161423fb6086d5b7a168ba59c79db4dbdc9ee1885de5c49e94fa82ed69bb19',
                            'okx':'dced3d551a0a429f909b7d515ad8f33632b668c13e25a7b7c969df2375a77153'}[venue]
    b = pd.DataFrame([[int(r[0])+STEP, *map(float,r[1:5]), float(r[6 if venue=='okx' else 5])]
                      for r in json.loads(path.read_text())],
                     columns=['t','open','high','low','close','volume'])
    validate(b)
    assert len(b) == 1200 and b.t.iat[-1] == 1798720200000
    return b, len(b)-D-1


def base_votes(venue, b, models):
    """Use the original JS guard on each prediction, never pass a label."""
    old, broad, light = models
    assert broad['trained_through'] == light['trained_through'] < b.t.iat[D]
    f = ev.features(b)
    assert list(f) == old['features']
    x = f.to_numpy()[D:]
    edge = np.column_stack([ev.probability(a,x)[:,1]+ev.probability(c,x)[:,1]-1.
                            for a,c in old['heads']])
    d1 = np.where(edge>0,1,-1)
    d6 = ev.d6.predict(b, broad)[D:]
    l1 = local.predict(b, light)[D:]
    payload = dict(venue=venue, bars=b.iloc[D-H:].to_dict('records'), base=d1.tolist(),
                   scores=d6.tolist(), cuts=broad['cuts'], localScores=l1.tolist())
    raw = subprocess.check_output(['node','--input-type=module','-e',check_g2.GUARD],
                                  cwd=check_g2.LIVE, input=json.dumps(payload,allow_nan=False),text=True)
    g2 = np.asarray(json.loads(raw), dtype=int)
    assert g2.shape == d1.shape == d6.shape == l1.shape
    assert ((g2==0) | (g2==np.sign(l1))).all()
    limit = sum(((b.high-b.low)/b.close).shift(k) for k in range(11,-1,-1))
    bp = np.clip(np.floor(limit.to_numpy()[D:]*10000/12*10+.5)/10, 15, 45)
    return g2, d1, edge, d6, l1, bp


def inputs(b, votes, j, h):
    g2, d1, edge, d6, l1, bp = votes
    s = g2[:,j]
    c = b.close.to_numpy()
    ix = np.arange(D,len(c))
    # Current aligned close followed by the 12 previous closes, all available at T.
    past = c[ix[:,None]-np.arange(13)]
    q = past[:,::3]
    step = s[:,None]*(q[:,:-1]/q[:,1:]-1)*1e4/bp[:,None]
    adverse = (step < 0).sum(axis=1)
    hour = s*(past[:,0]/past[:,-1]-1)*1e4/bp
    eff = s*(past[:,0]-past[:,-1])/np.maximum(np.abs(np.diff(past,axis=1)).sum(axis=1),1e-9)
    aligned = past*s[:,None]
    recovery = (aligned[:,0]-aligned.min(axis=1))/past[:,0]*1e4/bp
    lows = (aligned[:,:-1] < np.minimum.accumulate(aligned[:,::-1],axis=1)[:,::-1][:,1:]).sum(axis=1)
    # Earlier *G2* calls are features; use today's close, never their expiry label.
    lag = np.arange(1,h//5)
    prior = np.arange(len(ix))[:,None]-lag
    same = (prior>=0) & (s[:,None]!=0) & (s[np.maximum(prior,0)]==s[:,None])
    mark = s[:,None]*(past[:,[0]]/past[:,lag]-1)*1e4/bp[np.maximum(prior,0)]
    size = np.maximum(1,same.sum(axis=1))
    loss = ((mark<0)&same).sum(axis=1)/size
    worst = np.where(same,np.minimum(mark,0),0).min(axis=1)
    vol = (b.volume.rolling(3).mean()/b.volume.rolling(12).mean()).to_numpy()[D:]
    trend = (adverse>=3) & (hour<=-2) & (step[:,0]<0)
    x = pd.DataFrame(dict(q1=step[:,0],q2=step[:,1],q3=step[:,2],q4=step[:,3],
                          adverse=adverse,hour=hour,eff=eff,recovery=recovery,
                          breaks=lows,since_low=aligned.argmin(axis=1),
                          confirm=s*d1[:,j],d1_edge=s*edge[:,j],d6=s*d6[:,j],l1=s*l1[:,j],
                          volume=vol,volume_move=vol*step[:,0],pending=same.sum(axis=1),
                          loss=loss,worst=worst,drift=loss*hour,trend=trend.astype(float)))
    assert np.isfinite(x).all().all()
    return x, trend


def fit_head(x, y):
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale==0] = 1.
    z = np.clip((x-mean)/scale,-4.,4.)
    clf = LogisticRegression(C=1/(.1*len(x)), max_iter=1000,tol=1e-10).fit(z,y)
    assert clf.n_iter_[0]<1000
    return dict(n=len(x),positive=int(y.sum()),mean=mean.tolist(),scale=scale.tolist(),
                coef=clf.coef_[0].tolist(),bias=float(clf.intercept_[0]))


def train(venue):
    old = fit_base(venue,TRAIN)
    b = archive(venue,CAL)
    bars = b.iloc[TRAIN-D:CAL-2*H].reset_index(drop=True)
    votes = base_votes(venue,bars,old)
    heads = []
    for j,h in enumerate(ev.d1.HORIZONS):
        idx = np.arange(TRAIN,CAL-2*H)
        y = np.sign(b.close.to_numpy()[idx+h//5]-b.close.to_numpy()[idx])
        s = votes[0][:,j]
        use = (idx>=TRAIN+H) & (s!=0) & (y!=0)
        x,_ = inputs(bars,votes,j,h)
        head = fit_head(x.to_numpy()[use],(s[use]*y[use]>0).astype(int))
        used = idx[use]
        end = int(b.t.iat[used[-1]+h//5])
        assert b.t.iat[-1]-end >= 3600000 and b.t.iat[used[0]]-old[1]['trained_through']>=3600000
        heads.append(dict(h=h,features=list(x),first_t=int(b.t.iat[used[0]]),last_label=end,**head))
    return dict(venue=venue,base_through=old[1]['trained_through'],version='D8',heads=heads)


def infer(venue, bars, models, weights, period):
    assert weights['venue']==venue and weights['version']=='D8'
    votes = base_votes(venue,bars,models)
    g2, d1, edge, d6, l1, bp = votes
    t,p = bars.t.to_numpy()[D:],bars.close.to_numpy()[D:]
    for j,h in enumerate(ev.d1.HORIZONS):
        head = weights['heads'][j]
        x,trend = inputs(bars,votes,j,h)
        assert head['features']==list(x) and head['h']==h and head['last_label']+3600000<t[0]
        z = np.clip((x.to_numpy()-head['mean'])/head['scale'],-4.,4.)
        logit = z@head['coef']+head['bias']
        s = g2[:,j]
        corrected = np.where(logit<0,-s,s)
        rule = np.where(trend,-s,s)
        protected = guard(t,s,p,bp,h)
        assert np.array_equal(corrected!=0,s!=0) and np.array_equal(rule!=0,s!=0)
        assert ((protected==0)|(protected==s)).all()
        yield pd.DataFrame(dict(period=period,venue=venue,t=t,h=h,close=p,limit_bp=bp,
                                d1=d1[:,j],d6=np.sign(d6[:,j]).astype(int),l1=np.sign(l1[:,j]).astype(int),
                                prior=np.sign(p-bars.close.to_numpy()[D-12:-12]).astype(int),
                                g2=s,d8=corrected,r=rule,m=protected,margin=np.where(s,logit,np.nan)))


def lock(out):
    out.mkdir(parents=True,exist_ok=True)
    frames = []
    for venue in ev.SYMBOL:
        weights = train(venue)
        save(out/f'{venue}.json', weights)
        for period,n in [('90d',CAL),('dec',END),('incident',END)]:
            models = fit_base(venue,n)
            b,start = tape_for(venue,period)
            bars = b.iloc[start-D:-H].reset_index(drop=True)
            frames.extend(infer(venue,bars,models,weights,period))
            print(venue,period,len(bars)-D,flush=True)
    table = pd.concat(frames,ignore_index=True)
    assert not table.duplicated(['venue','t','h']).any()
    table.to_csv(out/'locked.csv.gz', index=False, float_format='%.10f',
                 compression={'method':'gzip','mtime':0})
    print(digest(out/'locked.csv.gz'))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    lock(parser.parse_args().out)
