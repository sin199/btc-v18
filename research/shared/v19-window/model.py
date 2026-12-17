"""V19 W01. Local features, event-weighted learning and chronological issuance."""
from contextlib import chdir
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

for variable in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[variable] = '1'

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
A02 = HERE.parent/'a02-timing'
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression, Ridge
from common import load, N, D, T
from simulate import factors, native
from integrity import okxdata

F = 300000
START = 275*D
BASE = ['Price','R15','Neutral','A02']
TIMING = ['PriceWindow','Window','Mix']
MODELS = TIMING + ['Dual','Value']


def inputs(k):
    """bars contains [time, o, h, l, c, BTC, buy BTC], with explicit missing taker data."""
    with chdir(ROOT):
        archived = load(k)
        valid = factors(archived,k)[-1]
        if k == 'bn':
            buy = archived[:,7]
        else:
            _, purchases, _, _, _, ok, _ = okxdata(archived)
            buy = np.where(ok, purchases.sum(1), np.nan)
    extra = pd.read_csv(HERE/'inputs/day.csv')
    bars = np.vstack([np.column_stack([archived[:,:6],buy]),
                      extra.loc[extra.venue==k].iloc[:,:7].to_numpy()])
    np.testing.assert_array_equal(bars[:,0],T+np.arange(N+D)*F)
    assert (bars[:,2]>=bars[:,[1,4]].max(1)).all() and (bars[:,3]<=bars[:,[1,4]].min(1)).all()
    return bars, np.r_[valid,np.ones(D,bool)]


def roll(x,n,what='mean'):
    return getattr(pd.Series(x).rolling(n),what)().to_numpy()


def features(b):
    _,o,h,l,c,v,buy = b.T
    r = 1e4*np.diff(np.log(c),prepend=np.nan)
    rv = lambda w: np.sqrt(roll(r*r,w))
    price = {}
    for w in (3,12,48,D):
        for name,z in [('sigma',rv(w)),('range',roll(np.log(h/l),w)),('volume',roll(v,w))]:
            price[f'{name}_{w}'] = np.log(np.maximum(z,1e-12))
    hour = roll(r,12,'sum')
    efficiency = abs(hour)/(roll(abs(r),12,'sum')+.1)
    sigma = np.sqrt(.5*(roll(r*r,12)+roll(r*r,D)))
    side = np.zeros(len(c))
    side[12:] = np.sign(c[12:]-c[:-12])
    phase = 2*np.pi*((b[:,0]+F)//F % D)/D
    for n in (1,2):
        price[f'sin{n}'] = np.sin(n*phase)
        price[f'cos{n}'] = np.cos(n*phase)
    price['weekend'] = (((b[:,0]+F)//(D*F)+3)%7>=5).astype(float)
    prev = lambda x,w: pd.Series(x).shift(w).to_numpy()
    price.update(abs_trend=abs(hour),efficiency=efficiency,ratio=rv(3)/(rv(48)+.1),
                 volume_change=np.log(roll(v,12)/prev(roll(v,12),12)))
    orient = {}
    for w in (12,48):
        hi,lo = roll(h,w,'max'),roll(l,w,'min')
        pos = (2*c-hi-lo)/np.maximum(hi-lo,.1)
        high,low = prev(hi,1),prev(lo,1)
        returned_up = np.maximum(0,h-high)*(c<=high)
        returned_down = np.maximum(0,low-l)*(c>=low)
        price[f'edge_{w}'] = abs(pos)
        price[f'sweep_{w}'] = 1e4*(returned_up+returned_down)/c
        orient[f'pos_{w}'] = pos*side
        orient[f'reject_{w}'] = 1e4*(returned_up-returned_down)*side/c

    delta = 2*buy-v
    flow = {}
    for w in (1,3,12,48):
        signed = roll(delta,w,'sum')/roll(v,w,'sum')
        change = roll(r,w,'sum')
        magnitude = abs(signed)
        strength = np.sign(signed)*change/(sigma*np.sqrt(w)+.1)
        # Signed flow with limited movement in its own direction is an absorption proxy.
        absorb = magnitude*np.maximum(0,1-strength)
        flow[f'cvd_{w}'] = magnitude
        flow[f'impact_{w}'] = strength*magnitude
        flow[f'absorb_{w}'] = absorb
        orient[f'move_{w}'] = change*side/(sigma*np.sqrt(w)+.1)
        orient[f'flow_{w}'] = signed*side
        orient[f'stall_{w}'] = absorb*np.sign(signed)*side
        if w==12:
            flow['cvd_change'] = abs(signed-prev(signed,12))
            flow['divergence'] = (signed*hour<0)*magnitude
    X = pd.DataFrame({**price,**flow,**orient})
    return X, list(price), list(flow), sigma, side.astype(int), efficiency>.5


def targets(c,op,stop):
    # Only call on the training prefix for learning. Every window is tied to its endpoint.
    shock = np.zeros(stop,dtype=int)
    move = c[12:stop]/c[:stop-12]-1
    shock[12:] = np.where(abs(move)>=.01-1e-12,np.sign(move),0)
    for e in np.flatnonzero(shock):
        s = shock[e]
        if s in shock[e-12:e]:
            continue
        first = next(j for j in range(e-11,e+1) if s*(c[j]/c[e-12]-1)>=.0025-1e-12)
        eligible = [i for i in range(e-12,min(first,e-1))
                    if s*(c[e]/c[i]-1)>=.0075-1e-12 and s*(c[e]/op[i+2]-1)>=.005-1e-12]
        yield e,s,first,eligible


def labels(bars,tr,stop):
    assert tr[-1]+12 < stop
    ids = {int(i):j for j,i in enumerate(tr)}
    weight = np.zeros(len(tr))
    count = 0
    past = bars[:stop]
    for e,_,first,window in targets(past[:,4],past[:,1],stop):
        points = [ids[i] for i in window if i in ids and i+2<=first]
        if points:
            count += 1
            weight[points] += 1/len(points)
    positive = weight>0
    assert 0 < positive.sum() < len(tr) and abs(weight.sum()-count)<1e-8
    weight[~positive] = count/(~positive).sum()
    return positive, weight, count


def scores(X,tr,query,y,C=None,weights=None):
    scale = StandardScaler().fit(X[tr])
    train = scale.transform(X[tr])
    test = scale.transform(X[query])
    if C is None:
        return Ridge(alpha=1000,solver='cholesky').fit(train,y).predict(test)
    fit = LogisticRegression(C=C,max_iter=1000,tol=1e-9).fit(train,y,sample_weight=weights)
    assert fit.n_iter_[0]<1000
    return fit.predict_proba(test)[:,1]


def new_neutral(k,b,ix):
    bank = json.loads((ROOT.parent/'web'/f'{k}.json').read_text())
    assert bank['venue']==k and bank['start']==b[N,0] and bank['expires']>=b[-1,0]+F
    c = b[:,4]
    past = np.log(c[ix[:,None]+np.arange(-23,1)]/c[ix,None])
    r = np.r_[np.nan,np.log(c[1:]/c[:-1])]
    sigma = np.sqrt(.5*(roll(r*r,12)+roll(r*r,D)))
    with tempfile.TemporaryDirectory() as td, chdir(td):
        subprocess.run(['g++','-O3','-std=c++17','-shared','-fPIC',ROOT/'paths.cpp','-o','calc.so'],check=True)
        counts = native(past,sigma[ix],np.array(bank['bank']))
    return counts[:,:2]/2048


def net(entry,finish,side,fee=5,slip=2):
    a = entry*(1+side*slip/10000)
    b = finish*(1-side*slip/10000)
    return (side*1e4*(b-a)-fee*(a+b))/entry


def fit_fold(k,b,feat,available,day,ref):
    X,price,flow,sigma,anchor,trend = feat
    idx = np.arange(len(b))
    a,split = (day-30)*D,day*D
    stop = min(split+30*D,N if day<365 else N+D)
    stop = stop-12 if day>=335 else stop
    tr = np.flatnonzero(available & (idx>=(day-90)*D) & (idx+12<a))
    cal = np.flatnonzero(available & (idx>=a) & (idx+12<split))
    te = np.flatnonzero(available & (idx>=split) & (idx<stop))
    ix = np.r_[cal,te]
    assert tr[-1]+12 < a <= cal[0] and cal[-1]+12 < split <= te[0]
    if day==365:
        path = new_neutral(k,b,ix)
    else:
        frame = ref[ref.seg==day].set_index('i')
        np.testing.assert_array_equal(te,frame.index[frame.test])
        path = frame.loc[ix,['NeutralUp','NeutralDn']].to_numpy()
    choice = np.sign(path[:,0]-path[:,1]).astype(int)
    priority = path.max(1)
    y,w,count = labels(b,tr,a)
    median = np.median(sigma[tr])
    high = sigma>median
    state = np.column_stack([high,trend])
    base = np.column_stack([X[price],state])
    full = np.column_stack([base,X[flow]])
    p = scores(base,tr,ix,y,.1,w)
    q = scores(full,tr,ix,y,.1,w)
    results = dict(Neutral=priority,PriceWindow=p,Window=q,Mix=q*priority)

    dt = tr[anchor[tr]!=0]
    unit = anchor[dt]
    entry,finish = b[dt+2,1],b[dt+12,4]
    directional = X.drop(columns=price+flow).to_numpy()
    z = np.column_stack([full,directional,directional*high[:,None],directional*trend[:,None]])
    cont = scores(z,dt,te,net(entry,finish,unit)>0,.01)
    rev = scores(z,dt,te,net(entry,finish,-unit)>0,.01)
    edge = scores(z,dt,te,np.clip(1e4*unit*(finish/entry-1),-300,300))
    part = pd.DataFrame(dict(i=te,seg=day,choice=choice[len(cal):],anchor=anchor[te],
                             high=high[te],trending=trend[te],cont=cont,rev=rev,edge=edge))
    detail = dict(venue=k,seg=day,train=len(tr),events=count,positive=y.sum(),cal=len(cal),
                  available=len(te),missing=stop-split-len(te),vol_cut=median,
                  train_last_label=tr[-1]+12,cal_first=cal[0],cal_last_label=cal[-1]+12,
                  test_first=te[0],test_last=te[-1])
    for name,values in results.items():
        cut = np.quantile(values[:len(cal)],.98)
        part[name+'_score'] = values[len(cal):]
        part[name+'_cut'] = cut
        detail[name+'_cut'] = cut
    return part,detail


def issue(k,b,mask,days):
    feat = features(b)
    valid = mask & np.isfinite(feat[0].to_numpy()).all(1)
    refs = pd.read_csv(ROOT/'ref/scores.csv',float_precision='round_trip')
    ref = refs[refs.k==k]
    pieces,folds = zip(*(fit_fold(k,b,feat,valid,d,ref) for d in days))
    frame = pd.concat(pieces,ignore_index=True)
    for m in ['Neutral',*TIMING]:
        active = (frame[m+'_score']>=frame[m+'_cut']) & (frame.choice!=0)
        sent = np.zeros(len(frame),int)
        last = -100
        for j in np.flatnonzero(active):
            if frame.i.iat[j]>last+6:
                sent[j] = frame.choice.iat[j]
                last = frame.i.iat[j]
        frame[m] = sent
    switch = np.sign(frame.cont-frame.rev).astype(int)
    frame['Dual'] = np.where(frame.Window!=0,frame.anchor*switch,0)
    frame['Value'] = np.where(switch*frame.edge>14,frame.Dual,0)
    if days[0]!=365:
        old = pd.read_csv(A02/'results/decisions.csv.gz')
        old = old[old.market==k].reset_index(drop=True)
        np.testing.assert_array_equal(old.i,frame.i)
        np.testing.assert_array_equal(old.Neutral,frame.Neutral)
        for m in BASE:
            frame[m] = old[m]
    return frame,list(folds)
