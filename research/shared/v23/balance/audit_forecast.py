"""Independent weight refit, A1 gating, prefix forecasts and streaming medians."""
import argparse
import math
from pathlib import Path
from statistics import median

from balance import (HERE, TRAIN, CAL, STEP, D, H, SIDES, RULES, guard, check, load, tape,
                     inputs, np, pd)
from cadence import admit
from core import probability, scores
from model import clocks
from verify_basis import raw_row
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler


def refit(b,model):
    m=model['price']
    x=inputs(b.iloc[:TRAIN].copy())[m['fields']]
    good=(b.volume.to_numpy()[:TRAIN]>0)
    # Each row must have 289 consecutive current/past bars and all 12 future bars.
    valid=np.flatnonzero(np.lib.stride_tricks.sliding_window_view(good,D+1+H).all(axis=1))+D
    assert len(valid)==model['n_train'] and b.t.iat[valid[-1]+H]==model['fit_end']
    idx=valid[:,None]+np.arange(1,H+1)
    c=b.close.to_numpy()
    anchor=c[valid,None]
    up=b.high.to_numpy()[idx]>=1.0025*anchor-1e-8
    dn=b.low.to_numpy()[idx]<=.9975*anchor+1e-8
    hit=up|dn
    first=hit.argmax(axis=1)
    delta=c[idx]-anchor
    close=np.abs(delta)>=anchor*.0035-1e-8
    j=np.arange(len(valid))
    sign=np.sign(delta[j,close.argmax(axis=1)])
    touch=up[j,first].astype(int)-dn[j,first].astype(int)
    ok=(first>=3)&hit.any(axis=1)&close.any(axis=1)&(touch==sign)
    scaler=StandardScaler().fit(x.loc[valid].values)
    np.testing.assert_allclose(scaler.mean_,m['mean'],rtol=1e-9,atol=1e-9)
    np.testing.assert_allclose(scaler.scale_,m['scale'],rtol=1e-9,atol=1e-9)
    z=np.clip(scaler.transform(x.loc[valid].values),-5,5)
    for n,s in enumerate(SIDES):
        target=ok&(sign==s)
        assert target.sum()==m['positives'][n]
        fit=LogisticRegression(C=.005,max_iter=1000,tol=1e-9).fit(z,target)
        assert np.max(np.abs(fit.coef_[0]-m['coef'][n]))<1e-7
        assert abs(fit.intercept_[0]-m['intercept'][n])<1e-7


def calendar(b,a):
    x=inputs(b)
    times=clocks(b,x).iloc[TRAIN:].dropna()
    assert list(times)==a['features']
    up,down=[probability(a['heads'][str(s)],times.values)[:,1]/cut
             for s,cut in zip(SIDES,a['cuts'])]
    ix=times.index[(np.maximum(up,down)>=1)&(up!=down)].values
    out=[]
    for block in (ix[ix<CAL],ix[ix>=CAL]):
        out.extend(i for i,keep in zip(block,admit(block,6,3)) if keep)
    return out,x


def run(out):
    guard()
    check('CALLS')
    read=lambda name:pd.read_csv(HERE/'forecasts'/name,float_precision='round_trip')
    calls=read('calls.csv')
    context=read('context.csv')
    rows=[]
    for (year,k),g in calls.groupby(['year','venue']):
        rec,model=load(year,k)
        m=model['price']
        b=tape(year,k)
        refit(b,model)
        a,tbl=calendar(b,rec['A1'])
        warm=context[(context.year==year)&(context.venue==k)]
        wanted=[i for i in a if i>=CAL and all(not (d*D-H<=i<d*D) for d in [365,455,635])]
        assert wanted==g.i.tolist()
        assert sorted(warm.i.tolist()+wanted)==a
        records=pd.concat([warm,g]).set_index('i')
        old=rec['V23']
        ratio=scores(old,tbl.loc[wanted].values)[0]/old['cuts']
        ref=dict(zip(wanted,np.sign(ratio[:,0]-ratio[:,1])))
        prior=math.log(m['positives'][0])-math.log(m['positives'][1])
        # raw_row computes each field separately. Spot-dependent fields are discarded.
        past=[]
        for i in a:
            info=records.loc[i]
            assert info.t==b.t.iat[i]
            vals=raw_row(b,b,i,1)
            z=[min(5,max(-5,(vals[f]-mu)/sd)) for f,mu,sd in zip(m['fields'],m['mean'],m['scale'])]
            probs=[1/(1+math.exp(-inter-sum(x*y for x,y in zip(z,beta))))
                   for inter,beta in zip(m['intercept'],m['coef'])]
            s=math.log(probs[0]/probs[1])
            assert abs(s-info.score)<1e-6
            d=i//D
            if i in ref:
                fixed=median(v for day,v in past if day<275)
                history=[v for day,v in past if d-60<=day<d]
                rolling=median(history) if len(history)>=20 else 0.
                assert len(history)==info.history
                assert abs(rolling-info.rolling_offset)<1e-6 and abs(fixed-info.fixed_offset)<1e-6
                assert abs(prior-info.prior_offset)<1e-12
                assert max(abs(probs[0]-info.p_up),abs(probs[1]-info.p_down))<2e-7
                sign=lambda v:int(np.sign(v)) or int(ref[i])
                actual=list(map(sign,[s,s-rolling,s-prior,s-fixed,ref[i],vals['ret12'],1,-1]))
                assert actual==info[list(RULES)].tolist()
            past.append((d,s))
        rows.append(dict(year=year,venue=k,training=model['n_train'],refits=2,
                         checked_calls=len(g),additional=len(warm)))
    pd.DataFrame(rows).to_csv(out,mode='x',index=False)
    print('verified',len(calls),'calls and',len(context),'prior scores')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
