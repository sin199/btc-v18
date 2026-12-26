"""Forecast at a second clock, using frozen weights and one new prespecified objective."""
from pathlib import Path
import gzip
import sys
import json
import numpy as np
import pandas as pd

from inputs import (EARLY, PACK, cents, limits, benchmark, complete, price_and_flow, FULL, DAY)
from market import read, ROOT, MIN, START, STOP, sha
from fit import source, target, solve, design, BOUNDARIES
from rank import margin, ranks, act

KEYS = ['R','G','H']


def shift(perp, spot, coin):
    high, low, close = cents(perp[:,[2,3,4]]).T
    k = np.arange(75,len(perp),30)
    cap, floor = limits(high,low,k,60)
    reference = benchmark(cap,floor,k,complete(perp,k,60))
    valid = (START+k*MIN>=EARLY-661*DAY)&(START+k*MIN<STOP-36*MIN)
    k,cap,floor,reference = [arr[valid] for arr in (k,cap,floor,reference)]
    assert np.isin(k%60,[15,45]).all()
    top,bottom = limits(high,low,k,10)
    a,b = complete(spot,k-2,61),complete(coin,k-2,61)
    status = np.select([~complete(perp,k,241),~np.isfinite(reference),500*top>501*bottom,
                        ~a&~b,~a,~b], ['perp','history','active','both','spot','coin'],default='ready')
    grid = pd.DataFrame({'t':START+k*MIN,'status':status})
    take = status=='ready'
    k,cap,floor,reference = [arr[take] for arr in (k,cap,floor,reference)]
    path = close[k[:,None]-1+np.arange(-240,1,15)]
    direct = path[:,-1]-path[:,0]
    total = np.abs(np.diff(path)).sum(1)
    er = direct/np.maximum(1,total)
    state = np.where(cap/floor<=reference,2,np.where((abs(direct)*5>=2*total)&(total>0),1,0))
    features = price_and_flow(k,perp,spot,coin,er,reference)
    data = pd.concat([pd.DataFrame(dict(t=START+k*MIN,i=k,state=state)),features],axis=1)
    return grid,data


def barrier(ref, hi, lo):
    upward = hi*500 >= ref[:,None]*501
    downward = lo*500 <= ref[:,None]*499
    first = lambda x: np.where(x.any(1), x.argmax(1), 99)
    up,down = first(upward),first(downward)
    return np.minimum(up,down),np.sign(down-up)


def learn(raw, b, p, old):
    """The input p is physically clipped before the purge, not at the end of the test."""
    train, base_y, unseen = target(raw,b,p)
    k = train.i.values
    span = k[:,None]+np.arange(36)
    assert np.max(p[span,0]) < b-121*DAY
    good = (p[span,5]>0).all(1)
    prices = cents(p[span[good],1:4])
    hi,lo = prices[:,:,1],prices[:,:,2]
    origin = cents(p[k[good]-1,4])
    labels = base_y[good].copy()
    for delay in (2,5):
        post = slice(delay,delay+30)
        before = barrier(origin,hi[:,:delay],lo[:,:delay])[0]
        minute, sign = barrier(prices[:,delay,0],hi[:,post],lo[:,post])
        keep = (before==99)&(minute>=5)&(minute<30)
        labels[:,0] *= keep&(sign==1)
        labels[:,1] *= keep&(sign==-1)
    subset = train.loc[good]
    x = design(subset,FULL,old['scale'])
    matrix = np.column_stack([subset.t.values,labels]).astype('<i8')
    meta = dict(start=b,n=len(subset),up=labels[:,0].sum(),down=labels[:,1].sum(),
                dropped_interior=(~good).sum(),dropped_endpoints=unseen,
                last=int(subset.t.iloc[-1])+35*MIN,cutoff=b-121*DAY,labels=sha(matrix.tobytes()))
    return [solve(x,labels)],meta


def predict(raw, original, heads):
    parts = []
    for b,e in zip(BOUNDARIES[:-1],BOUNDARIES[1:]):
        weights = original[str(b)]['common']
        current = raw[(raw.t>=b-120*DAY)&(raw.t<e)]
        f = current[['t','i','state']].copy()
        f['s15'] = np.sign(current.r15).astype(int)
        f['s240'] = np.sign(current.r240).astype(int)
        for key in KEYS:
            params = dict(coef={'G':heads[str(b)]},scale=weights['scale']) if key=='H' else weights
            values = margin(current,params,'G' if key=='H' else key)
            f[key] = values
            f[key+'_n'], f[key+'_ge'] = ranks(current.t.values,current.state.values,values)
        parts.append(f[f.t>=b])
    calls = pd.concat(parts,ignore_index=True)
    assert (calls.t<STOP-40*MIN).all()
    for key in KEYS:
        calls[key+'_act'] = act(calls.t.values,calls[key].values,calls[key+'_n'].values,
                                calls[key+'_ge'].values,20)
    return calls


def run(cache, derived, out):
    assert __debug__
    original = json.loads(gzip.decompress((ROOT/'fits/weights.json.gz').read_bytes()))
    common = source(derived,'feature.digest')
    out.mkdir(exist_ok=False)
    cal, shifted = shift(*(read(cache,key) for key in ('perp','spot','coin')))
    cal.to_csv(out/'shifted_grid.csv.gz',compression=PACK,index=False)
    shifted.to_csv(derived/'phase.csv.gz',compression=PACK,index=False,mode='x')
    (out/'phase.digest').write_text(sha((derived/'phase.csv.gz').read_bytes())+'  phase.csv.gz\n')
    heads,notes = {},[]
    for b in BOUNDARIES[:-1]:
        weights,meta = learn(common,b,read(cache,'perp',until=b-121*DAY),original[str(b)]['common'])
        heads[str(b)] = weights
        notes.append(meta)
    pd.DataFrame(notes).to_csv(out/'training.csv',index=False)
    (out/'heads.json').write_text(json.dumps(heads,sort_keys=True,indent=2,allow_nan=False)+'\n')
    original_lock = pd.read_csv(ROOT/'locked/calls.csv.gz').query('common==1')
    for phase, raw in [(0,common),(15,shifted)]:
        calls = predict(raw,original,heads)
        if phase==0:
            names = [x for x in calls.columns if x in original_lock.columns]
            np.testing.assert_array_equal(calls[names].values,original_lock[names].values)
        calls.to_csv(out/('calls'+str(phase)+'.csv.gz'),compression=PACK,index=False)
        print('phase',phase,len(calls),'eligible')
        print((calls[[k+'_act' for k in KEYS]]==1).sum())


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
