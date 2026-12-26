"""Rebuild every FA decision with a second window scan, scalar features and logit equations."""
from bisect import bisect_left, insort
from collections import defaultdict
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from scipy.special import expit
from check_inputs import M, ROOT, series, utc

DAY = M*1440
SCOPE = [('fit','2021-12-01','2023-05-31'),('cal','2023-06-01','2023-11-30'),
         ('test','2023-12-01','2026-12-01')]


def candidate_index(p):
    # Each rolling view ends just before the break. Late equal touches are rejected separately.
    high, low = np.rint(100*p[:, 2:4]).astype(np.int64).T
    hi = sliding_window_view(high[:-5], 240).max(1)
    lo = sliding_window_view(low[:-5], 240).min(1)
    begin = np.arange(240, len(p)-4)
    extreme = ((high[begin]*10000 >= hi*10001) | (low[begin]*10000 <= lo*9999))
    for a in np.flatnonzero(extreme):
        i = a + 240
        if high[i:i+5].max() >= hi[a] and low[i:i+5].min() <= lo[a]:
            continue
        sign = 1 if high[i] > hi[a] else -1
        level = hi[a] if sign == 1 else lo[a]
        hist = high[a:i] if sign == 1 else low[a:i]
        last = np.flatnonzero(hist == level)[-1]
        if last > 230 or not (p[a:i+5, 5] > 0).all():
            continue
        stamp = int(p[i+4, 0]) + M
        for name, start, end in LIMITS:
            if start <= stamp <= end:
                yield i, stamp, name, sign, level, last


LIMITS = [(name, utc(start), utc(end)-75*M) for name,start,end in SCOPE]


def ratio(a, b):
    return (a-b)*10000/b


def flow(block):
    return (2*block[:, 7].sum()-block[:, 5].sum())/block[:, 5].sum()


def rebuild(p, spot):
    for i, t, period, s, lev, last in candidate_index(p):
        before = p[i-240:i]
        block = p[i:i+5]
        side = 2 if s > 0 else 3
        far = max if s > 0 else min
        high = round(before[:, 2].max()*100)
        low = round(before[:, 3].min()*100)
        age = 240-last
        alt = 0
        prices = np.rint(before[:, side]*100).astype('int64')
        closes = np.rint(before[:, 4]*100).astype('int64')
        near = np.flatnonzero(abs(lev-prices[:231])*10000 <= lev*5)
        for c in near[::-1]:
            if abs(last-c) < 20:
                continue
            lo, hi = sorted([c, last])
            if (s*(lev-closes[lo+1:hi])*10000 >= 10*lev).any():
                alt = 240-c
                break
        now = round(block[-1, 4]*100)
        state = np.sign(np.rint(block[3:, 4]*100)-lev)*s
        vb, v = [round(block[0, j]*1e8) for j in (7, 5)]
        va = vb if s == 1 else v-vb
        q = block[0, 8] if s == 1 else block[0, 6]-block[0, 8]
        avg = before[:, 5].sum()/240
        close = block[-1, 4]
        top, bottom = max(block[:, 2]), min(block[:, 3])
        weight = (2*vb-v)/v
        angle = 2*np.pi*((t%DAY)/DAY)
        vi = np.rint(block[:, 5]*1e8).astype('int64')
        bi = np.rint(block[:, 7]*1e8).astype('int64')
        f = dict(t=t, period=period, s=s, level_cents=lev, age=age, other_age=alt,
                 range_bin=sum(10000*(high-low)>=low*h for h in [50,100,200]),
                 dist_bin=sum(10000*abs(now-lev)>=h*lev for h in [5,15]),
                 back=int(max(state)<0), hold=int(min(state)>0), strong=int(20*va>=11*v),
                 log_age=np.log(age), range_bp=ratio(high,low),
                 rms60=np.linalg.norm(ratio(before[-60:,4],before[-60:,1]))/np.sqrt(60),
                 r5=ratio(close, block[0,1]), last=ratio(close, block[-1,1]),
                 tip=ratio(round(block[0,side]*100),lev),
                 tip5=ratio(round(far(block[:,side])*100),lev), distance=ratio(now,lev),
                 location=.5 if top==bottom else (close-bottom)/(top-bottom),
                 sin=np.sin(angle), cos=np.cos(angle), weekend=int(pd.Timestamp(t,unit='ms').weekday()>4),
                 repeat=int(alt!=0), repeat_s=s if alt else 0, repeat_flow=weight if alt else 0,
                 aggr=weight, after_aggr=flow(block[1:]), before_aggr=flow(before[-15:]),
                 relvol=np.log(block[0,5]/avg), after_vol=np.log(sum(block[1:,5])/(4*avg)),
                 vs_taker=ratio(close, q*1e8/va) if va else 0., no_taker=int(va==0),
                 trend=np.sign(now-round(before[-10,1]*100)), flow=np.sign(sum(2*bi-vi)))
        f.update({f'r{h}':ratio(before[-1,4], before[-h,1]) for h in [15,60,240]})
        z = spot[i-240:i+5]
        f['common'] = int(np.all(z[:, 5]>0))
        if f['common']:
            line = far(z[:240, side])
            a = flow(z[240:241])
            basis = ratio(before[:,4], z[:240,4])
            f.update(spot_before=ratio(z[239,4],z[225,1]),spot_hit=ratio(z[240,4],z[240,1]),
                     spot_after=ratio(z[-1,4],z[241,1]),spot_aggr=a,spot_after_aggr=flow(z[241:]),
                     spot_tip=ratio(z[240,side],line),spot_distance=ratio(z[-1,4],line),
                     basis=ratio(close,z[-1,4])-np.median(basis),
                     ret_spread=f['r5']-ratio(z[-1,4],z[240,1]), flow_spread=weight-a)
        yield f


def model_check(p, events, calls, meta):
    x = events[events.common==1].copy()
    train = x[x.period=='fit']
    idx = np.searchsorted(p[:,0],train.t)
    locs = idx[:,None]+[1,5,31,35]
    good = np.min(p[locs,5],axis=1)>0
    assert good.sum()==meta['nfit'] and p[locs.max(),0]<utc('2023-05-31')
    y = p[locs[good,2:],1]-p[locs[good,:2],1]
    assert (x.period=='cal').sum()==meta['ncal']
    errors = []
    for key, model in meta['models'].items():
        arr = x[model['columns']].to_numpy()
        sample = arr[x.period=='fit'][good]
        mu, sig = sample.mean(0), sample.std(0)
        sig[sig==0] = 1
        np.testing.assert_allclose(mu,model['mean'],atol=5e-9,rtol=0)
        np.testing.assert_allclose(sig,model['sd'],atol=5e-9,rtol=0)
        z = np.column_stack([np.ones(len(x)), np.clip((arr-mu)/sig,-5,5)])
        fit = z[x.period=='fit'][good]
        cal, test = (x.period==a for a in ['cal','test'])
        preds = {}
        for lab, sign in [('long',1),('short',-1)]:
            info = model[lab]
            coef = np.r_[info['intercept'], info['coef']]
            preds[sign] = prob = expit(z@coef)
            labels = (np.min(y*sign, axis=1)>0).astype(float)
            assert info['positives']==labels.sum()
            grad = fit.T@(prob[x.period=='fit'][good]-labels)
            grad[1:] += 20*coef[1:]
            residual = abs(grad).max()/len(fit)
            assert residual < 1.e-6, residual
            errs = abs(prob[test]-calls.loc[calls.common==1,key+'_'+lab].to_numpy())
            assert errs.max() < 5e-9, errs.max()
            errors.append(dict(model=key, side=lab, gradient=float(residual), max_score_delta=float(errs.max())))
        win = np.sign(preds[1]-preds[-1])
        eligible = np.zeros(len(x),bool)
        for lab, sign in [('long',1),('short',-1)]:
            winners = sorted(preds[sign][(win==sign)&cal],reverse=True)
            cutoff = winners[83] if len(winners)>=84 else 0.
            assert abs(cutoff-model[lab]['cutoff'])<5e-9
            eligible |= (win==sign)&(preds[sign]>=cutoff)
        valid = calls.common.eq(1)
        np.testing.assert_array_equal(win[test],calls.loc[valid,key+'_side'])
        np.testing.assert_array_equal(eligible[test], calls.loc[valid,key+'_ok'])
        assert calls.loc[~valid,key+'_ok'].sum()==0
    return errors


def check_actions(calls):
    active = {}
    history = defaultdict(list)
    used = []
    for a in calls.itertuples():
        assert a.state == ('back' if a.back else 'hold' if a.hold else 'other')
        assert a.FA01_ok == a.strong*a.repeat*a.back
        assert a.recover_ok==a.back and a.repeat_only_ok==a.back*a.repeat and a.flow_only_ok==a.back*a.strong
        assert a.fade_ok==a.pursue_ok==1 and a.pursue_side==a.s
        assert all(getattr(a,n+'_side')==-a.s for n in ('FA01','repeat_only','flow_only','recover','fade'))
        for key in ('FA01','recover','flow_only','repeat_only','fade','pursue','P','F','S'):
            send = getattr(a,key+'_ok') and a.t-active.get(key,0)>=60*M
            assert send==getattr(a,key)
            if send:
                active[key]=a.t
        key = (a.s, (a.t%DAY)//(DAY//4), a.range_bin, a.dist_bin)
        if a.flow_only_ok and not a.repeat:
            history[key].append(a.t)
        control = 0
        if a.FA01:
            for c in reversed(history[key]):
                if not 60*M<=a.t-c<=180*DAY:
                    continue
                i = bisect_left(used,c)
                if (i==0 or c-used[i-1]>=60*M) and (i==len(used) or used[i]-c>=60*M):
                    insort(used,c)
                    control=c
                    break
        assert control==a.control
    return len(used)


def run(cache, path):
    p, spot = [series(cache, k) for k in ['perp','spot']]
    events = pd.DataFrame(rebuild(p, spot))
    given = pd.read_csv(path, float_precision='round_trip')
    assert set(events)==set(given)
    pd.testing.assert_frame_equal(events[given.columns],given,atol=5e-8,rtol=0,check_dtype=False)
    calls = pd.read_csv(ROOT/'locked/decisions.csv.gz',float_precision='round_trip')
    fields = [f for f in calls if f in events]
    pd.testing.assert_frame_equal(events.loc[events.period=='test',fields].reset_index(drop=True),
                                  calls[fields], check_dtype=False,check_exact=True)
    meta = json.loads((ROOT/'locked/models.json').read_text())
    models = model_check(p,events,calls,meta)
    return dict(events=len(events),test=len(calls),matches=check_actions(calls),models=models)


if __name__ == '__main__':
    assert __debug__
    info=run(*map(Path,sys.argv[1:3]))
    with Path(sys.argv[3]).open('x') as out:
        print(json.dumps(info,indent=2,sort_keys=True),file=out)
    print(info)
