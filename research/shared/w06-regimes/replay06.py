"""Strict daily retraining and original-opportunity scoring. No network calls."""
import argparse
from collections import defaultdict
from pathlib import Path

from inputs06 import (W05,KEYS,PERIODS,END,D,F,T,old,prior,checks,source,reference05,
                      np,pd,read_csv,measure,log_method,divide)
from design06 import features,pair,forecast,choose
from study import write

FORCED = ['Pool','State','Lag','Scale','Tilt','OwnLag','Cross']
GATED = [m+'Net' for m in FORCED]
METHODS = ['Neutral',*FORCED,*GATED,'Guard','OldGuard','OriginalNet','Follow','Reverse','Wait']
SHORT = ['Pool','State','OwnLag','Cross']


def issue(t,k,phase,ctx,base,ref):
    start,end = PERIODS[phase]
    c = ctx.local
    slots = np.arange(start*D,end*D-12)
    ready = c.valid[slots]&np.isin(slots,base.index)
    q = slots[ready]
    old_rows = ref.index.intersection(slots)
    np.testing.assert_array_equal(np.isin(old_rows,q),ref.loc[old_rows,'ready'])
    assert (base.loc[base.index.intersection(slots).difference(q)]==0).all()
    parts = []
    old_fits = read_csv(W05/'scale/fit.csv')
    for d in range(start,end):
        test = q[q//D==d]
        z,fit = forecast(ctx,d,test,12)
        short,fit3 = forecast(ctx,d,test,3)
        tag = dict(venue=k,phase=phase)
        t['fits'].extend([dict(**tag,**f) for f in (fit,fit3)])
        for m in SHORT:
            z[m+'Mu3'] = short[m+'Mu']
        z['seg'] = start+30*((d-start)//30)
        parts.append(z)
    g = pd.concat(parts)
    np.testing.assert_array_equal(g.i,q)
    g['Neutral'] = base.loc[q].values.astype(int)
    g['scale'],g['trending'],g['state'] = c.scale[q],c.trend[q],c.state[q]
    g['high'] = g.state==2
    g['hour'] = c.hour[q]
    g['outside'] = c.scale[q]>c.peak[q]
    aligned = ref.loc[ref.index.intersection(q)]
    np.testing.assert_array_equal(g.loc[aligned.index,'Neutral'],aligned.Neutral)
    np.testing.assert_allclose(g.loc[aligned.index,'scale'],aligned.scale)
    g['Impact'] = aligned.ImpactUp+aligned.ImpactDown
    for d in g.seg.unique():
        train = np.arange((d-60)*D,(d-30)*D-12)
        tr = train[c.valid[train]]
        mag = np.abs(c.b[tr+12,4]/c.b[tr+2,1]-1)*1e4
        factor = (mag/c.scale[tr]).mean()
        peak = c.scale[tr].max()
        row = old_fits[(old_fits.venue==k)&(old_fits.seg==d)]
        if len(row):
            np.testing.assert_allclose([factor,peak],[row.factor.item(),row.maximum.item()])
        rows = q[g.seg.values==d]
        g.loc[rows,'fixed_amp'] = c.scale[rows]*factor
        g.loc[rows,'old_max'] = peak
    g['old_outside'] = g.scale>g.old_max
    for m in FORCED:
        forced,filtered,_ = choose(g[m+'Mu'].values,g.Neutral.values)
        g[m] = np.where(g.Neutral,forced,0)
        g[m+'Net'] = np.where(g.Neutral,filtered,0)
    g['Guard'] = g.StateNet.mask(g.outside,0)
    g['OldGuard'] = g.StateNet.mask(g.old_outside,0)
    keep = old.net(1.,1+g.StateMu/1e4,g.Neutral)>0
    g['OriginalNet'] = g.Neutral.where(keep,0)
    for m,s in [('Follow',1),('Reverse',-1)]:
        g[m] = np.where(g.Neutral,np.where(g.hour!=0,s*np.sign(g.hour),g.Neutral),0).astype(int)
    g['Wait'] = 0
    trace = g.drop(columns='i').reindex(slots)
    trace.index.name = 'i'
    t['decisions'].append(trace.reset_index().assign(venue=k,phase=phase,ready=ready))
    return g


def diagnostics(t,k,phase,b,g):
    for sample,x in [('ready',g),('fixed',g[g.Neutral!=0])]:
        i = x.i.to_numpy()
        tag = dict(venue=k,phase=phase,sample=sample)
        # Older estimates exist only up to the W05 cutoff. Always compare equal rows.
        horizon = 1e4*np.abs(b[i+12,4]/b[i+2,1]-1)
        groups = dict(all=np.ones(len(i),bool),high=x.high,trend=x.state==1,range=x.state==0,
                      high_up=x.high&(x.hour>0),high_down=x.high&(x.hour<0),
                      outside=x.outside,old_outside=x.old_outside)
        cols = ['scale','fixed_amp','Impact','pool_amp','state_amp']
        for label,idx in groups.items():
            for scope,mask in [('full',idx),('aligned',idx&x.Impact.notna())]:
                for m in cols:
                    if m=='Impact' and scope=='full' and x.Impact.isna().any():
                        continue
                    y = horizon[mask]
                    pred = x.loc[mask,m].to_numpy()
                    assert np.isfinite(pred).all()
                    err = pd.Series(pred-y)
                    t['magnitude'].append(dict(**tag,scope=scope,group=label,model=m,n=len(y),
                         actual=pd.Series(y).mean(),estimate=pd.Series(pred).mean(),
                         bias=err.mean(),mae=err.abs().mean(),rmse=np.sqrt((err**2).mean())))
        for h,suffix in [(3,'3'),(12,'')]:
            a,z = b[i+2,1],b[i+h,4]
            for m in SHORT:
                mu = x[m+'Mu'+suffix].values
                raw,filtered,best = choose(mu,x.Neutral.values if sample=='fixed' else 0)
                for label,s in [(m,raw),(m+'Net',filtered)]:
                    net = np.where(s,old.net(a,z,s),0)
                    if sample=='fixed' and h==12:
                        np.testing.assert_array_equal(x[label],s)
                    for side in [0,1,-1]:
                        keep = s==side if side else s!=0
                        n = sum(keep)
                        t['horizons'].append(dict(**tag,h=h,method=label,side=side,total=len(i),
                            n=n,fallback=sum(keep&~x.common.values),right=divide(sum((s*(z-b[i,4])>0)&keep),n),
                            delayed=divide(sum((s*(z-a)>0)&keep),n),forecast=divide(best[keep].sum(),n),
                            net=divide(net[keep].sum(),n),per_row=divide(net[keep].sum(),len(i))))
                    if h==3 and sample=='fixed':
                        t['short'].append(pd.DataFrame(dict(**tag,i=i,method=label,mu=mu,best=best,
                               s=s,entry=a,finish=z,net=net)))


def opportunity(t,g,b,a,tag,m):
    x = g[g.Neutral!=0].copy()
    side = {'OriginalNet':'Neutral','Guard':'State','OldGuard':'State','Wait':'Neutral'}.get(
            m,m.removesuffix('Net'))
    x['s'] = x[side]
    x['keep'] = x[m]!=0
    x['net'] = old.net(b[x.i+2,1],b[x.i+12,4],x.s)
    x['random'] = x.groupby(['seg','s']).net.transform('mean')
    picked = x[x.keep]
    skipped = x[~x.keep]
    np.testing.assert_array_equal(picked.i,a.i)
    np.testing.assert_array_equal(picked.s,a.s)
    np.testing.assert_allclose(picked.net,a.net_bp)
    best = a.net_bp.max()
    t['selection'].append(dict(**tag,unfiltered=side,n=len(x),taken=len(a),per_taken=a.net_bp.mean(),
          per_original=divide(a.net_bp.sum(),len(x)),random_keep=divide(picked.random.sum(),len(x)),
          excess=divide((picked.net-picked.random).sum(),len(x)),
          omitted_wins=sum(skipped.net>0),missed_profit=skipped.net.clip(lower=0).sum(),
          omitted_losses=sum(skipped.net<0),avoided_loss=-skipped.net.clip(upper=0).sum(),
          best=best,without_best=divide(a.net_bp.sum()-best,len(a)-1) if len(a)>1 else np.nan,
          without_best_original=divide(a.net_bp.sum()-best,len(x)) if len(a) else np.nan))
    return np.where(x.keep,x.net,0.)


def evaluate(t,k,phase,g,b,cash,gap):
    start,end = PERIODS[phase]
    universe = [r for r in old.targets(b[:,4],b[:,1],end*D) if r[0]>=start*D+12]
    fixed = g[g.Neutral!=0]
    comp = fixed[['i','Neutral','seg','state','hour','outside','old_outside','PoolNet','StateNet']].copy()
    counts = {}
    for m in METHODS:
        tag = dict(venue=k,phase=phase,method=m)
        a,e = measure(b,g,m,universe,cash)
        a.loc[gap[a.i+13]>gap[a.i+2],'funded_bp'] = np.nan
        log_method(b,a,e,t,tag,range(start,end,30))
        for rec,s in zip(t['summary'][-3:],(0,1,-1),strict=True):
            part = a[a.s==s] if s else a
            rec.update(funded_n=part.funded_bp.count(),net_positive=(part.net_bp>0).mean(),
                       f1=divide(2*rec['hits'],rec['n']+rec['events']))
        val = opportunity(t,g,b,a,tag,m)
        if m in ('Neutral','PoolNet','StateNet'):
            comp[m+'_bp'] = val
            counts[m] = (len(a),e.hit.sum(),e.early.sum(),(~a.hit).mean())
        if m=='Neutral':
            ref = e.copy()
        t['changes'].append(dict(**tag,flipped=sum(a.s.values*fixed.loc[a.i,'Neutral'].values<0),
                  removed=len(fixed)-len(a),lost_hits=sum(ref.hit&~e.hit),new_hits=sum(~ref.hit&e.hit),
                  lost_early=sum(ref.early&~e.early),new_early=sum(~ref.early&e.early)))
    comp['diff'] = comp.StateNet_bp-comp.PoolNet_bp
    comp['day'] = comp.i//D
    t['paired'].append(comp.assign(venue=k,phase=phase))
    return comp,counts


def test(t,k,run):
    x,counts = run['main']
    prev = pd.concat([run[p][0] for p in ['older','earlier']])
    bins = x.groupby('day')['diff'].agg(['sum','size']).reindex(range(275,365),fill_value=0)
    starts = np.random.default_rng(190606).integers(90,size=(10000,13,1))
    draw = ((starts+np.arange(7))%90).reshape(10000,91)[:,:90]
    num,den = bins.values[draw].sum(1).T
    distribution = num[den>0]/den[den>0]
    lo,hi = np.quantile(distribution,[.0125,.9875])
    benefit = len(distribution)>=9900 and lo>0 and prev['diff'].mean()>0
    n,h,e,f = counts['StateNet']
    _,oh,oe,of = counts['Neutral']
    t['tests'].append(dict(venue=k,n=len(x),taken=n,changed=sum(x.StateNet!=x.PoolNet),
        improved=sum(x['diff']>0),neutral=x.Neutral_bp.mean(),pool=x.PoolNet_bp.mean(),
        state=x.StateNet_bp.mean(),delta=x['diff'].mean(),lo=lo,hi=hi,valid=len(distribution),
        prior_n=len(prev),prior_delta=prev['diff'].mean(),increment=benefit,
        trading_history=benefit and n>=50 and x.StateNet_bp.mean()>max(0,x.Neutral_bp.mean()),
        alert_constraints=bool(h>=oh and e>=oe and f<=of)))


def run(out):
    if out.exists():
        raise FileExistsError(out)
    checks()
    t = defaultdict(list)
    data,base,contexts = {},{},{}
    for k in KEYS:
        data[k],base[k] = source(k)
        contexts[k] = features(data[k])
        for label,first,stop in [('trailing_year',2*D,END),('tail',END-96,END)]:
            ix = slice(first,stop)
            t['coverage'].append(dict(venue=k,period=label,start=T+first*F,end=T+stop*F,
               bars=stop-first,aligned=np.isfinite(data[k][1][ix]).sum(),
               decision_ready=contexts[k].valid[ix].sum(),warmup=max(0,31*D-first)))
    for k,other in zip(KEYS,KEYS[::-1]):
        ctx = pair(contexts[k],contexts[other])
        cash,gap = prior.funding(k,END)
        ref = reference05(k)
        comparison = {}
        for phase in PERIODS:
            g = issue(t,k,phase,ctx,base[k],ref)
            print(k,phase,len(g),flush=True)
            diagnostics(t,k,phase,ctx.local.b,g)
            comparison[phase] = evaluate(t,k,phase,g,ctx.local.b,cash,gap)
        test(t,k,comparison)
    write(out,t)
    print(pd.DataFrame(t['tests']).to_string(index=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    run(parser.parse_args().output)
