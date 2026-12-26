"""Second path: rebuild all inputs by grouping complete minutes, no production feature functions."""
from pathlib import Path
import sys
import json
import numpy as np
import pandas as pd
from check_inputs import series, utc, M

DAY = M*1440
ORIGIN = utc('2021-01-01')
BEGIN = utc('2022-12-01')
END = utc('2026-12-01')
TEST = utc('2023-12-01')


def block(values, end, n):
    return np.lib.stride_tricks.sliding_window_view(values,n)[end-n]


def hours(x, y, ok, k):
    # Establish two interleaved hour calendars. 673 includes the current period.
    thresholds = np.full(len(k), np.nan)
    for shift in [0,30]:
        take = k%60==shift
        end = len(x) - (len(x)-shift)%60
        model = lambda series: series[shift:end].reshape(-1,60)
        ranges = model(x).max(1)/model(y).min(1)
        ranges[~model(ok).all(1)] = np.nan
        past = block(ranges, (k[take]-shift)//60 - 1,672)
        count = np.isfinite(past).sum(1)
        values = np.full(len(count),np.nan)
        for j in range(0,len(count),4096):
            part = past[j:j+4096]
            pos = .25*(count[j:j+len(part)]-1)
            good = count[j:j+len(part)]>=640
            sorted_hours = np.sort(part[good],axis=1)
            lower = np.floor(pos[good]).astype(int)
            rows = np.arange(len(lower))
            left = sorted_hours[rows,lower]
            right = sorted_hours[rows,lower+1]
            weight = pos[good]-lower
            values[j:j+len(part)][good] = np.where(weight<.5, left+(right-left)*weight,
                                                        right-(right-left)*(1-weight))
        thresholds[take] = values
    return thresholds


def audit(folder, derived):
    perp, spot, coin = (series(folder,n) for n in ('perp','spot','coin'))
    close = np.rint(perp[:,4]*100).astype('int64')
    high = np.rint(perp[:,2]*100).astype('int64')
    low = np.rint(perp[:,3]*100).astype('int64')
    t = np.arange(BEGIN-661*DAY,END-36*M,30*M)
    k = (t-ORIGIN)//M
    ref = hours(high,low,perp[:,5]>0,k)
    price = block(high,k,10).max(1)*1000<=1002*block(low,k,10).min(1)
    has = lambda arr: block(arr[:,5]>0,k-2,61).all(1)
    a,b = has(spot),has(coin)
    reason = np.where(a, np.where(b,'ready','coin'),np.where(b,'spot','both')).astype(object)
    reason[~price] = 'active'
    reason[~np.isfinite(ref)] = 'history'
    reason[~block(perp[:,5]>0,k,241).all(1)] = 'perp'
    ledger = pd.read_csv(derived/'calendar.csv.gz')
    np.testing.assert_array_equal(t,ledger.t)
    np.testing.assert_array_equal(reason,ledger.status)
    use = np.isin(reason,['ready','coin'])
    k,t,ref,base = k[use],t[use],ref[use],reason[use]=='ready'
    full = block(close,k,241)[:,::15]
    movement = np.diff(full,axis=1)
    direct = movement.sum(1)/np.maximum(1,abs(movement).sum(1))
    features = {'efficiency':direct}
    state = (abs(direct)>=.4).astype(int)
    for w in (1,5,15,60,240):
        delta = close[k-1]-close[k-w-1]
        features[f'r{w}'] = delta*10000/close[k-w-1]
    for w in (10,60,240):
        cap = block(high,k,w).max(1)
        floor = block(low,k,w).min(1)
        if w==60:
            state[cap/floor<=ref] = 2
        features[f'span{w}'] = 10000*(cap-floor)/floor
        features[f'loc{w}'] = np.where(cap==floor,.5,(close[k-1]-floor)/np.maximum(cap-floor,1))
    features['vs_quartile'] = features['span60'] - (ref-1)*10000
    for key, src, ix in [('u',perp,k), ('s',spot,k-2), ('b',coin,k[base]-2)]:
        total = block(src[:,5],ix,60)
        market_buys = block(src[:,7],ix,60)
        for w in (5,15,60):
            net = (market_buys[:,-w:]*2-total[:,-w:]).sum(1)/total[:,-w:].sum(1)
            features[key+'net'+str(w)] = net
        features[key+'vol'] = total[:,-5:].mean(1)/total.mean(1)
        if key=='u':
            continue
        aux = block(src[:,4],ix,61)
        future = block(perp[:,4],ix,61)
        gap = aux[:,1:]/future[:,1:]-1
        features[key+'displacement'] = np.sum(gap[:,-1:]-gap,axis=1)*(1e4/60)
        for w in (5,30):
            ret = lambda a:(a[:,-1]-a[:,-1-w])/a[:,-1-w]
            features[key+'lag'+str(w)] = (ret(aux)-ret(future))*10000
        if key=='b':
            for col, vals in features.items():
                if col.startswith('b'):
                    aligned = np.full(len(k),np.nan)
                    aligned[base] = vals
                    features[col] = aligned
    frame = pd.DataFrame(dict(t=t,i=k,state=state,**features))
    errors = {}
    for name, mask in [('features',base),('extended',np.ones(len(k),bool))]:
        expected = pd.read_csv(derived/(name+'.csv.gz'),float_precision='round_trip')
        recompute = frame.loc[mask,expected.columns]
        assert set(expected.columns)==(set(frame.columns) if name=='features'
                                        else {s for s in frame.columns if not s.startswith('b')})
        np.testing.assert_array_equal(expected.values[:,:3],recompute.values[:,:3])
        error = np.max(np.abs(expected.values-recompute.values))
        assert error < 1e-9
        errors[name] = dict(rows=len(expected), columns=len(expected.columns)-3, max_error=float(error))
    return {'slots':len(ledger), 'matches':errors}


if __name__=='__main__':
    assert __debug__
    result = audit(Path(sys.argv[1]),Path(sys.argv[2]))
    print(result)
    with Path(sys.argv[3]).open('x') as f:
        print(json.dumps(result,indent=2,sort_keys=True),file=f)
