"""W02. Forecast code, including strictly past training pairs and daily calibration."""
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
W01 = HERE.parent/'v19-window'
sys.path.insert(0,str(W01))
import model as prior
from model import ROOT, T, N, D, F, START, targets, net
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

DAYS = (275,305,335)
DYNAMIC = {'Adaptive':'FlowOI','AdaptiveNeutral':'Neutral'}


def lag(x,n=1):
    return pd.Series(x).shift(n).to_numpy()


def interest(k,table):
    grid = table.ts_ms.to_numpy()
    np.testing.assert_array_equal(grid,T+np.arange(183*D,N,48)*F)
    # Binance snapshots at t, OKX 4h aggregates labeled t. Only use after one additional bar.
    release = grid+(1 if k=='bn' else 49)*F
    idx = np.searchsorted(release,T+(np.arange(N)+1)*F,side='right')-1
    value = table[k+'_btc'].to_numpy()
    if k=='okx':
        value = np.where(table.okx_ok,value,np.nan)
    assert (value[np.isfinite(value)]>0).all()
    oi = np.log(np.where(idx>=0,value[idx],np.nan))
    return oi-lag(oi,48),oi-lag(oi,D)


def minutes(k):
    if k=='bn':
        with np.load(ROOT/'minute.npz') as z:
            return z['v'],z['buy'],z['c']
    m = np.load(ROOT/'okx-minute.npz')['a']
    return tuple(np.pad(m[:,:,j],((184*D,0),(0,0)),constant_values=np.nan) for j in [7,8,6])


def design(k,b,mask,table,minute,depth):
    x,_,_,sigma,_,trend = prior.features(b)
    valid = mask & np.isfinite(x.to_numpy()).all(1)
    c = b[:,4]
    v,buy,cm = minute
    for ref,obs in [(b[:,5],v.sum(1)),(b[:,6],buy.sum(1)),(c,cm[:,-1])]:
        np.testing.assert_allclose(ref[valid],obs[valid],rtol=1e-7,atol=1e-6)
    signed = 2*buy-v
    early = signed[:,:2].sum(1)/v[:,:2].sum(1)
    late = signed[:,2:].sum(1)/v[:,2:].sum(1)
    hour = 1e4*(c/lag(c,12)-1)
    hour_flow = prior.roll(signed.sum(1),12,'sum') / prior.roll(v.sum(1),12,'sum')
    impact = 1e4*np.log(cm[:,1]/lag(c))/(sigma+.1)
    retrace = 1e4*np.log(c/cm[:,1])/(sigma+.1)
    price = x[['sigma_3','sigma_12','sigma_48','sigma_288','efficiency','abs_trend',
               'volume_change','edge_12','edge_48','sweep_12','sweep_48']].to_numpy()
    flow = np.column_stack([price,abs(early),abs(late),abs(late-early),abs(hour_flow),
                  early*impact,-early*retrace,-early*late,abs(impact),abs(retrace),
                  -impact*retrace,hour_flow*hour])
    short,long = interest(k,table)
    oi = np.column_stack([flow,short,long,abs(short),abs(long),short*abs(hour_flow),
                          short*abs(hour),short*hour_flow*hour,long*abs(hour_flow)])
    groups = dict(PricePair=price,Flow=flow,FlowOI=oi)
    # Signed orientation for long and short net-positive classifiers.
    direction = np.column_stack([oi,early,late,hour_flow,hour,impact,retrace,
        short*hour_flow,short*hour,x.reject_12*np.sign(hour),x.reject_48*np.sign(hour)])
    if k=='bn':
        assert ((depth.sec0.dropna().between(0,90)) & (depth.sec1.dropna().between(210,295))).all()
        p,q,u,w = [lag(depth[name]) for name in ('bid0','ask0','bid1','ask1')]
        bal = (u-w)/(u+w)
        change = bal-(p-q)/(p+q)
        # Recovery of the side consumed by net active flow over the prior bar's first 2 minutes.
        aggressive = lag(early)
        refill = np.where(aggressive>=0,np.log(w/q),np.log(u/p))
        groups['Book'] = np.column_stack([oi,abs(bal),abs(change),aggressive*change,
                                         refill,abs(aggressive)*refill,np.log((u+w)/(p+q))])
        assert np.isfinite(groups['Book'][valid & (np.arange(N)>=185*D)]).all()
    ready = valid & np.isfinite(direction).all(1)
    return dict(groups=groups,direction=direction,sigma=sigma,trend=trend,hour=hour,ready=ready)


def raw_inputs(k):
    b,mask = prior.inputs(k)
    depth = pd.read_csv(ROOT/'depth.csv') if k=='bn' else None
    return b[:N],mask[:N],pd.read_csv(HERE/'inputs/oi.csv'),minutes(k),depth


def strata(data,tr):
    vol,hour = data['sigma'],data['hour']
    cut = np.quantile(vol[tr],[.25,.5,.75])
    by_vol = np.searchsorted(cut,vol,side='right')
    move = (hour>50).astype(int)-(hour< -50).astype(int)
    clock = (np.arange(N)+1)%D//48
    group = clock*12+by_vol*3+move+1
    raw = np.column_stack([np.log(vol),hour])
    return group,raw/raw[tr].std(axis=0),cut


def pair(b,ix,start,stop,group,space):
    """No test pair information is used by fit(). Negatives cannot be any early positive."""
    assert ix[0]>=start and ix[-1]+12<stop
    pool = set(ix)
    all_pos = set()
    eligible = []
    for e,_,first,window in targets(b[:stop,4],b[:stop,1],stop):
        if e<start:
            continue
        slots = [i for i in window if i+2<=first and i in pool]
        all_pos.update(slots)
        if slots and e>=start+12:
            eligible.append((e,slots))
    negatives = np.array(sorted(pool-all_pos),dtype=int)
    by_group = {g:negatives[group[negatives]==g] for g in np.unique(group[ix])}
    rows = []
    for e,slots in eligible:
        event = []
        for i in slots:
            candidates = by_group[group[i]]
            candidates = candidates[abs(candidates-i)>12]
            if not len(candidates):
                continue
            ds = ((space[candidates]-space[i])**2).sum(1)
            order = np.argsort(ds,kind='stable')[:10]
            event.append([(e,i,candidates[j],np.sqrt(ds[j]),1/len(order)) for j in order])
        for matches in event:
            rows.extend((e,i,j,dist,w/len(event)) for e,i,j,dist,w in matches)
    tab = pd.DataFrame(rows,columns=['e','pos','neg','distance','weight'])
    assert len(tab)>0
    np.testing.assert_allclose(tab.groupby('e').weight.sum(),1.)
    return tab,len(eligible)


def scale(raw,tr):
    base = raw[tr]
    return np.clip((raw-base.mean(0))/np.maximum(base.std(0),1e-10),-5,5)


def logistic(x,y,C,w=None,bias=True):
    fit = LogisticRegression(C=C,fit_intercept=bias,tol=1e-9,max_iter=1000).fit(x,y,sample_weight=w)
    assert fit.n_iter_[0]<1000
    return fit


def adjust(raw,tr,pairs,query):
    x = scale(raw,tr)
    diff = x[pairs.pos]-x[pairs.neg]
    w = pairs.weight.to_numpy()/2
    y = np.ones(len(diff))
    fit = logistic(np.vstack([diff,-diff]),np.r_[y,-y],.1,np.tile(w,2),False)
    return np.exp(np.clip(.25*fit.decision_function(x[query]),-np.log(2),np.log(2)))


def fold(b,data,ref,d):
    ix = np.flatnonzero(data['ready'])
    start,split,end = (d-90)*D,(d-30)*D,d*D
    tr = ix[(ix>=start)&(ix+12<split)]
    cal = ix[(ix>=split)&(ix+12<end)]
    te = ix[(ix>=end)&(ix<end+30*D)&(ix+12<N)]
    assert tr[-1]+12<split<=cal[0] and cal[-1]+12<end<=te[0]
    recent = ix[(ix>=end-12)&(ix<end)]
    q = np.r_[cal,recent,te]
    offset = len(cal)+len(recent)
    z = ref.loc[ref.seg==d].set_index('i').loc[q]
    choice = np.sign(z.NeutralUp-z.NeutralDn).to_numpy(int)
    baseline = z[['NeutralUp','NeutralDn']].max(axis=1).to_numpy()
    cat,dist,quartiles = strata(data,tr)
    matched,possible = pair(b,tr,start,split,cat,dist)
    scores = {'Neutral':baseline}
    for m,x in data['groups'].items():
        scores[m] = baseline*adjust(x,tr,matched,q)
    out = pd.DataFrame(dict(i=te,choice=choice[offset:],seg=d,
          high=data['sigma'][te]>quartiles[1],trending=data['trend'][te]))
    desc = dict(seg=d,train=len(tr),cal=len(cal),test=len(te),train_last=tr[-1]+12,cal_first=cal[0],
            cal_last=cal[-1]+12,test_first=te[0],test_last=te[-1],eligible=possible,
            matched=matched.e.nunique(),pairs=len(matched),q25=quartiles[0],q50=quartiles[1],q75=quartiles[2])
    for m,s in scores.items():
        out[m+'_score'] = s[offset:]
        desc[m+'_cut'] = np.quantile(s[:len(cal)],.98)
        out[m+'_cut'] = desc[m+'_cut']
    for name,base in DYNAMIC.items():
        out[name+'_score'] = out[base+'_score']
        cut = np.empty(len(te))
        for day in range(d,d+30):
            prior_rows = (q>=(day-30)*D)&(q+12<day*D)
            assert q[prior_rows].max()+12<day*D
            cut[te//D==day] = np.quantile(scores[base][prior_rows],.98)
        out[name+'_cut'] = cut
    x = scale(data['direction'],tr)
    for name,sign in [('long',1),('short',-1)]:
        y = net(b[tr+2,1],b[tr+12,4],sign)>0
        out[name] = logistic(x[tr],y,.01).predict_proba(x[te])[:,1]
    return out,desc,matched

def references(k,b,mask):
    """Restore the 12 purged bars only for later days' rolling score quantiles."""
    from verify import brute  # research/verify.py, independent V18 simulation in price levels
    refs = pd.read_csv(ROOT/'ref/scores.csv',float_precision='round_trip')
    old = refs.loc[refs.k==k,['seg','i','NeutralUp','NeutralDn']]
    banks = pd.read_csv(ROOT/'ref/banks.csv')
    add = []
    c = b[:,4]
    r2 = np.r_[np.nan,np.log(c[1:]/c[:-1])**2]
    vol = np.sqrt(.5*(prior.roll(r2,D)+prior.roll(r2,12)))
    for d in DAYS:
        idx = banks.loc[(banks.k==k)&(banks.seg==d),'i'].to_numpy()
        assert len(idx)==1024 and idx.max()+12<(d-30)*D
        future = np.column_stack([c[idx[:,None]+np.arange(1,13)],b[idx+2,1]])
        bank = np.log(future/c[idx,None])/vol[idx,None]
        for i in range(d*D-13,d*D):
            if not mask[i]:
                continue
            a,z = brute(np.log(c[i-23:i+1]/c[i]),vol[i],bank)[:2]/2048
            if i==d*D-13:
                np.testing.assert_array_equal(old.loc[(old.seg==d)&(old.i==i),
                    ['NeutralUp','NeutralDn']].values[0],[a,z])
            else:
                add.append(dict(seg=d,i=i,NeutralUp=a,NeutralDn=z))
    return pd.concat([old,pd.DataFrame(add)],ignore_index=True)


def dispatch(frame):
    methods = [s[:-6] for s in frame if s.endswith('_score')]
    for m in methods:
        last = -100
        alert = np.zeros(len(frame),int)
        for r in np.flatnonzero((frame[m+'_score']>=frame[m+'_cut'])&(frame.choice!=0)):
            if frame.i.iat[r]-last>6:
                last = frame.i.iat[r]
                alert[r] = frame.choice.iat[r]
        frame[m] = alert
    frame['Direction'] = np.where(frame.FlowOI!=0,np.sign(frame.long-frame.short),0).astype(int)
    return methods+['Direction']
