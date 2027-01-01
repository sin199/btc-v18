"""Fit confidence calibration on early labels, then score fixed later windows."""
import json
from pathlib import Path
import sys

from lock import KEY, HERE, np, pd, STEP
sys.path.insert(0, str(HERE.parent))
from engine import amount
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

DAY = 86400000
MIN = 60000
X = ['side','d1','d6','l1','quarter','hour']


def prices(features):
    old = pd.read_csv(HERE.parent/'t9'/'results'/'ledger.csv.gz',
        usecols=[*KEY,'delay','g2','w','actual','entry','exit_px','reason','w_net14','w_net30'],low_memory=False)
    old = old[old.delay.isin([2,5])]
    merged = features[features.period!='fresh'].merge(old,on=KEY+['g2','w'],validate='one_to_many')
    assert len(merged)==2*181176-4169*6
    tables = [merged]
    for (v,h), group in features[features.period=='fresh'].groupby(['venue','h']):
        close = pd.read_csv(HERE/'inputs'/f'{v}-new-1m.csv.gz').set_index('t').close
        t = group.t.to_numpy()
        p = close.loc[t+5*MIN].to_numpy()
        q = close.loc[t+(int(h)+5)*MIN].to_numpy()
        net = [np.where(group.w.ne(0),amount(p,q,group.w.to_numpy(),fee,slip),np.nan)
               for fee,slip in ((5,2),(10,5))]
        tables.append(group.assign(delay=5,entry=p,exit_px=q,actual=np.sign(q-p),
                                   reason='',w_net14=net[0],w_net30=net[1]))
    return pd.concat(tables,ignore_index=True)


def blocks(t, numer, denom):
    """Resample complete seven-day circular blocks on a common UTC date grid."""
    n = np.asarray(numer,dtype=float)
    w = np.asarray(denom,dtype=float)
    t = (np.asarray(t,dtype=np.int64)-STEP)//DAY
    if len(t)==0:
        return [None,None]
    d = t-t.min()
    days = int(d.max())+1
    if days<10 or len(np.unique(d[w>0]))<10:
        return [None,None]
    rng = np.random.default_rng(2301)
    pick = (rng.integers(0,days,(5000,(days+6)//7,1))+np.arange(7))%days
    idx = pick.reshape(5000,-1)[:,:days]
    weights = np.bincount(d,w,minlength=days)[idx].sum(1)
    value = np.bincount(d,n,minlength=days)[idx].sum(1)
    return [float(q) for q in np.quantile(value[weights>0]/weights[weights>0],[.025,.975])]


def spaced(t,h):
    keep = np.zeros(len(t),dtype=bool)
    next_t = 0
    for i, now in enumerate(t):
        if now>=next_t:
            keep[i] = True
            next_t = now+h*MIN
    return keep


def reference(report):
    rows, config = [], {}
    for (period,v,h), b in report[(report.delay==5)&(report.w!=0)&
                                  report.period.isin(['90d','recent'])].groupby(['period','venue','h']):
        b=b.sort_values('t').copy()
        b['spaced']=spaced(b.t,h)
        names=['issued','missing','verified','correct','flat','spaced_issued','spaced_missing',
               'spaced_verified','spaced_correct','spaced_flat']
        for side, g in b.groupby('w'):
            good = g.actual.notna()
            win = g.actual.eq(side) & good
            flat = g.actual.eq(0)&good
            take = g.spaced.to_numpy()
            values=[len(g),sum(~good),sum(good),sum(win),sum(flat),sum(take),sum(take&~good),
                    sum(take&good),sum(take&win),sum(take&flat)]
            low,high = blocks(b.t,b.w.eq(side)&b.actual.eq(side),b.w.eq(side)&b.actual.notna())
            days = ((g.t[good]-STEP)//DAY).nunique()
            rows.append(dict(zip(['period','venue','h','side',*names,'low','high','days'],
                                 [period,v,h,side,*values,low,high,days],strict=True)))
            d = config.setdefault(v,{}).setdefault(str(h),{}).setdefault(str(side),{})
            d[period]=dict(n=int(values[2]),hits=int(values[3]),days=int(days),
                           spaced=int(values[7]),spacedHits=int(values[8]),
                           low=round(low,5) if low is not None else None,
                           high=round(high,5) if high is not None else None)
    return pd.DataFrame(rows),config


def comparisons(data):
    rows, fitted = [], []
    start = int(data.loc[data.period.eq('90d'),'t'].min())//DAY*DAY
    cut = start+60*DAY
    for (v,h), g in data[data.w.ne(0)].groupby(['venue','h']):
        z = g[X].clip(-4,4).to_numpy()
        y = g.actual.eq(g.w).to_numpy().astype(float)
        train = (g.period.eq('90d') & g.delay.eq(5) & g.actual.notna() &
                 (g.t+(h+5+60)*MIN<cut)).to_numpy()
        assert train.sum()>8000
        scale=StandardScaler().fit(z[train])
        model=LogisticRegression(C=.1,solver='lbfgs',tol=1e-10).fit(scale.transform(z[train]),y[train])
        p = model.predict_proba(scale.transform(z))[:,1]
        xs = g.w.to_numpy()
        baseline = {int(s):float((y[train&(xs==s)].sum()+1)/(sum(train&(xs==s))+2)) for s in (-1,1)}
        p0 = np.where(xs==1,baseline[1],baseline[-1])
        limit = float(np.quantile(p[train],.75))
        fitted.append(dict(venue=v,h=int(h),mean=scale.mean_.tolist(),scale=scale.scale_.tolist(),
                           intercept=float(model.intercept_[0]),weights=model.coef_[0].tolist(),
                           p25Top=limit,baseline=baseline,n=int(train.sum())))
        g = g.assign(prob=p,base=p0,hit=y,high=p>=limit)
        for (period,delay), group in g.groupby(['period','delay']):
            q=group[group.t>=cut].copy() if period=='90d' else group.copy()
            q=q.sort_values('t')
            valid=q.actual.notna()
            top=q.high&valid
            samples=spaced(q.t,h)&valid
            gap=(q.base-q.hit)**2-(q.prob-q.hit)**2
            lo,hi=blocks(q.t,gap.where(valid,0),valid)
            rows.append(dict(period=period,venue=v,h=h,delay=delay,total=len(q),n=sum(valid),
                hits=int(q.loc[valid,'hit'].sum()),brier0=((q.base-q.hit)**2)[valid].mean(),
                brier=((q.prob-q.hit)**2)[valid].mean(),gain=gap[valid].mean(),low=lo,high=hi,
                topN=sum(top),topHits=int(q.loc[top,'hit'].sum()),topNet14=q.loc[top,'w_net14'].mean(),
                topNet30=q.loc[top,'w_net30'].mean(),baseNet14=q.loc[valid,'w_net14'].mean(),
                spacedN=sum(samples),spacedHits=int(q.loc[samples,'hit'].sum()),
                topSpacedN=sum(samples&top),topSpacedHits=int(q.loc[samples&top,'hit'].sum())))
    return pd.DataFrame(rows),fitted


if __name__=='__main__':
    out = Path(sys.argv[2])
    out.mkdir(parents=True,exist_ok=True)
    joined = prices(pd.read_csv(sys.argv[1]))
    assert joined.loc[joined.w.ne(0),'w'].eq(joined.loc[joined.w.ne(0),'g2']).all()
    ref, public = reference(joined)
    scores, train = comparisons(joined)
    ref.to_csv(out/'reference.csv',index=False,float_format='%.8f')
    scores.to_csv(out/'scorecard.csv',index=False,float_format='%.8f')
    (out/'fit.json').write_text(json.dumps(dict(features=X,models=train),indent=2,allow_nan=False)+'\n')
    (out/'confidence-data.mjs').write_text('export const confidenceReference = '+json.dumps(
        public,ensure_ascii=False,indent=2,allow_nan=False)+';\n')
    print(scores[scores.h.eq(30)].round(5).to_string(index=False))
