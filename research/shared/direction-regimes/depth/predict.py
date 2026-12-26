"""Pair depth with a price/flow control and a one-day lag control. No test labels."""
import gzip
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.special import expit
from fit import BOUNDARIES, solve, scaling, design, target
from inputs import FULL, PACK, PRIMARY, DAY, MIN
from market import sha, read, ROOT
from depth.parse import NEW
from rank import ranks, act

METHODS = ['B0','D','Y']
COLUMNS = {'B0':FULL,'D':FULL+['d_'+key for key in NEW],'Y':FULL+['y_'+key for key in NEW]}
DATES = [stamp for stamp in BOUNDARIES if stamp>=PRIMARY]
assert len(DATES)==13 and DATES[0]==PRIMARY


def generate(raw, p, b, end):
    # The smaller 180-day common window is imposed before the original date and purge checks.
    all_train = raw[raw.t>=b-301*DAY]
    train,y,dropped = target(all_train,b,p)
    assert train.t.min()>=b-301*DAY and train.t.max()+35*MIN<b-121*DAY
    sample = np.column_stack([train.t,y]).astype('<i8')
    meta = dict(start=b,first_allowed=b-301*DAY,first=int(train.t.min()),cutoff=b-121*DAY,
                last=int(train.t.max())+35*MIN,n=len(train),up=y[:,0].sum(),down=y[:,1].sum(),
                dropped=dropped,labels=sha(sample.tobytes()))
    assert min(meta['up'],meta['down'])>0 and len(train)>=80
    block = raw[(raw.t>=b-120*DAY)&(raw.t<end)]
    calls = block[['t','i','state']].copy()
    calls['book'] = np.sign(block.d_near).astype(int)
    calls['lagbook'] = np.sign(block.y_near).astype(int)
    calls['s15'] = np.sign(block.r15).astype(int)
    weights = {}
    for key in METHODS:
        cols = COLUMNS[key]
        scale = scaling(train[cols].values)
        x = design(train,cols,scale)
        coefficients = solve(x,y)
        model = np.asarray(coefficients)
        xx = design(block,cols,scale)
        pr = expit(xx@model[:,1:].T+model[:,0])
        scores = np.rint((pr[:,0]-pr[:,1])*1e8).astype(int)
        calls[key] = scores
        calls[key+'_n'],calls[key+'_ge'] = ranks(block.t.values,block.state.values,scores)
        weights[key] = dict(scale=scale,coefficients=coefficients)
        np.testing.assert_allclose(np.array(scale)[:,:31],np.array(weights['B0']['scale']),atol=1e-11)
    return calls[calls.t>=b],weights,meta


def run(cache,derived,inputs,locked):
    assert __debug__
    pin,filename = (inputs/'depth.digest').read_text().split()
    assert sha((derived/filename).read_bytes())==pin
    raw = pd.read_csv(derived/filename,float_precision='round_trip')
    assert raw.t.is_monotonic_increasing and raw.t.is_unique
    result,weights,training = [],{},[]
    for b,e in zip(DATES,DATES[1:]):
        calls,fit,meta = generate(raw,read(cache,'perp',until=b-121*DAY),b,e)
        result.append(calls)
        weights[str(b)] = fit
        training.append(meta)
    frame = pd.concat(result,ignore_index=True)
    np.testing.assert_array_equal(frame.t,raw.t[raw.t>=PRIMARY])
    for key in METHODS:
        frame[key+'_act'] = act(frame.t.values,frame[key].values,frame[key+'_n'].values,
                                frame[key+'_ge'].values,20)
    old = pd.read_csv(ROOT/'locked/calls.csv.gz').query('common==1 and t>=@PRIMARY')
    names = ['t','i','state','s15']
    original = old[names+['G','G_act']]
    merged = original.merge(frame,on=names,how='left',validate='1:1')
    merged['available'] = merged.D.notna().astype(int)
    assert merged.available.sum()==len(frame) and (merged.G_act==1).sum()==980
    merged = merged.fillna(0).astype('int64')
    locked.mkdir(exist_ok=False)
    merged.to_csv(locked/'calls.csv.gz',index=False,compression=PACK)
    pd.DataFrame(training).to_csv(locked/'training.csv',index=False)
    data = json.dumps(weights,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    (locked/'weights.json.gz').write_bytes(gzip.compress(data,mtime=0))
    print('G clock coverage',int(merged[merged.G_act==1].available.sum()),'/980')
    print('new calls',(frame[[k+'_act' for k in METHODS]]==1).sum().to_dict())


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
