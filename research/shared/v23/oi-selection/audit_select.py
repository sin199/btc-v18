"""Recover both logistic heads, thresholds, chronological emissions, and model disagreement."""
from audit_market import ROOT,json,np,pd,eq,read,Path,sys,expit,PRICE,EXTRA


def validate(fit,cal,test,h,k,side,name):
    cols = PRICE if name=='price' else PRICE+EXTRA
    assert h['cols']==cols and len(fit)==h['n']
    assert fit.t.max()+3600000==h['mature']<cal.t.min() and cal.t.max()<test.t.min()
    mean,sd = fit[cols].mean(),fit[cols].std(ddof=0).replace(0,1)
    eq(h['mean'],mean)
    eq(h['sd'],sd)
    def x(f,delay=False):
        a = f[[('lag_'+key if delay and key in EXTRA else key) for key in cols]].values
        return np.c_[np.ones(len(a)),np.clip((a-mean.values)/sd.values,-5,5)]
    beta = np.array([h['hit'],h['sustained']]).T
    z = x(fit)
    grad = z.T@(expit(z@beta)-fit[['hit','sustained']].values.astype(float))
    grad[1:] += beta[1:]*100
    residual = np.max(abs(grad))/len(z)
    assert residual<1.e-6
    def score(f,lag=False):
        z = x(f,lag)
        return (1/(1+np.exp(-(z@beta)))).mean(axis=1)
    rank = ((len(cal)-1)*95+99)//100
    cutoff = sorted(score(cal))[rank]
    eq(cutoff,h['cutoff'])
    for key in (['price'] if name=='price' else ['full','stale']):
        a = test[test.ready]
        s = score(a,key=='stale')
        eq(s,a[key+'_score'])
        eq(s>=cutoff,a[key+'_pass'])
        assert not test.loc[~test.ready,key+'_pass'].any()
        assert test.loc[~test.ready,key+'_score'].isna().all()
    return dict(venue=k,side=side,model=name,train=len(fit),calibration=len(cal),
                max_gradient=residual,threshold=cutoff)


def run(out):
    fit,cal,test = [read(ROOT/'locked'/(s+'.csv.gz')) for s in ['training','calibration','calls']]
    models = json.loads((ROOT/'locked/models.json').read_text())
    results = []
    for (k,s),t in test.groupby(['venue','side']):
        def subset(a):
            return a[(a.venue==k)&(a.side==s)&a.ready]
        for key in ('price','full'):
            results.append(validate(subset(fit),subset(cal),t,models[k][str(s)+'_'+key],k,s,key))
    for k,t in test.groupby('venue'):
        assert t.t.is_monotonic_increasing
        diff = t.groupby('year').t.diff().dropna()
        assert (diff>=1800000).all()
        for key in ('price','full','stale'):
            seen = set()
            for r in t.itertuples():
                day = (r.t-300000)//86400000
                send = getattr(r,key+'_pass') and day not in seen
                assert send==getattr(r,key)
                if send:
                    seen.add(day)
    pd.DataFrame(results).to_csv(out/'heads.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
