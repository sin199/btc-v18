"""Audit minute first passage, denominators and factor contributions by all 24 orders."""
from itertools import permutations
from review_policy import (ROOT,Path,sys,read,oi,pd,np,json,check,ProcessPoolExecutor,collect,forecast,FEATURES)
from lead import classify,FIELDS

PERIODS = dict(main=[2024,2025],first=[2024],second=[2025],recent=[2026],tail=[1222],spring=[2023])
METRICS = FIELDS+['hit5','hit30','sustained','fade5','trend5','trend60','long','short']
MASKS = [f'm{i}' for i in range(16)]


def order_average(z):
    if not np.isfinite(z).all():
        return np.full(4,np.nan)
    parts = np.zeros(4)
    for order in permutations(range(4)):
        old = 0
        for i in order:
            new = old+(1<<i)
            parts[i] += z[new]-z[old]
            old = new
    return parts/24


def contributions(tab,z,brier):
    ref = tab.set_index('feature').loc[FEATURES]
    for data,item,alone in [(z,'marginal_acc','lift'),(brier,'marginal_brier','brier_change')]:
        np.testing.assert_allclose(order_average(data),ref[item],atol=1.e-12,rtol=0)
        np.testing.assert_allclose(data[[1,2,4,8]]-data[0],ref[alone],atol=1.e-12,rtol=0)


def one_year(k,y,f,models,stamps):
    independent = collect(k,y,stamps).set_index('t').loc[f.t]
    b,m,v,_ = oi.market(k,y)
    squared = []
    for side in (-1,1):
        sub = independent[independent.side==side]
        h = models[('spring' if y==2023 else 'standard')+str(side)]
        z = np.column_stack([forecast(sub,h[str(i)])[:,0] for i in range(16)])
        loss = (z-sub.hit.to_numpy()[:,None])**2
        loss[~sub.ok] = np.nan
        squared.append(pd.DataFrame(loss,columns=MASKS,index=sub.index))
    loss = pd.concat(squared).loc[f.t].reset_index(drop=True)
    frames = []
    for d in [15,89]:
        values = []
        for r in f.itertuples():
            row = classify(m,v,int(b.t.iat[0])-300000,r,d)
            if row[0]:
                values.append(row+[False]*8)
                continue
            begin = (r.j+1)*5+(1 if d==15 else 2)
            changes = m[begin:begin+30,3].astype('int64')-int(m[begin,0])
            target = changes*r.side
            k0 = (r.j+1)*5
            sign = int(np.sign(changes[14]))
            tr = 1 if m[k0-1,3]>=m[k0-5,0] else -1
            hour = 1 if m[k0-1,3]>=m[k0-60,0] else -1
            values.append(row+[target[4]>0,target[-1]>0,row[1] and sum(target>0)>15,
                               sign==-tr,sign==tr,sign==hour,sign==1,sign==-1])
        g = f.assign(delay=d)
        g[METRICS] = np.array(values,dtype=bool)
        frames.append(g)
    out = f[['year','block','side','mask']].copy()
    out[MASKS] = loss.values
    return frames,out


def audit(k):
    sub = read(ROOT/'locked/frozen.csv.gz').query('venue==@k').copy()
    rolling = read(ROOT/'rolling/clocks.csv.gz').query('venue==@k')
    for col in ['recent_fit','blend']:
        sub[col] = sub.t.isin(rolling.loc[rolling[col],'t'])
    models = json.loads((ROOT/'locked/models.json').read_text())[k]
    available = read(ROOT.parent/'oi-selection/data/metrics.csv.gz')
    stamps = set(available.dropna().t)
    frames,losses = [],[]
    for year,f in sub.groupby('year'):
        g,l = one_year(k,year,f.reset_index(drop=True),models,stamps)
        frames.extend(g)
        losses.append(l)
    f = pd.concat(frames,ignore_index=True)
    ls = pd.concat(losses,ignore_index=True)
    summary = read(ROOT/'bars/summary.csv').query("venue==@k")
    factors = read(ROOT/'bars/features.csv').query("venue==@k")
    for (period,d,s),group in summary.groupby(['period','delay','side']):
        yrs = PERIODS[period]
        a = f[(f.delay==d)&f.year.isin(yrs)]
        if s:
            a = a[a.side==s]
        strata = ['year','side',(a.block-1)//3]
        matched = a.groupby(strata).right.transform('mean')
        for r in group.itertuples():
            flag = a[r.method]
            g = a[flag]
            assert len(g)==r.n and r.eligible==len(a)
            np.testing.assert_array_equal(g[METRICS].sum(),[getattr(r,name) for name in METRICS])
            np.testing.assert_allclose([g.right.mean(),matched[flag].mean()],[r.accuracy,r.matched],rtol=0,atol=1e-12)
            for name in ['right','sustained','strict']:
                assert a.loc[~flag,name].sum()==getattr(r,'missed_'+name)
            assert (r.added,r.added_right)==(sum(flag&~a.m0),sum(flag&~a.m0&a.right))
            assert (r.lost,r.lost_right)==(sum(~flag&a.m0),sum(~flag&a.m0&a.right))
        if d==89 and s:
            tab = factors[(factors.period==period)&(factors.side==s)]
            z = group.set_index('method').loc[MASKS,'accuracy'].values
            errors = ls[(ls.side==s)&ls.year.isin(yrs)][MASKS].mean().values
            contributions(tab,z,errors)
    checks = read(ROOT/'bars/followup.csv').query("venue==@k")
    for r in checks.itertuples():
        g = ls[(ls.year==r.year)&(ls.block==r.block)&(ls.side==r.side)]
        bit = 1<<FEATURES.index(r.feature)
        assert r.allowed==bool(r.mask&bit) and g['mask'].eq(r.mask).all()
        delta = g['m'+str(bit)].mean()-g.m0.mean()
        assert abs(delta-r.delta)<1.e-12 and r.helpful==(delta<0)
        assert r.false_allow==(r.allowed and delta>=0) and r.missed==(not r.allowed and delta<0)
    early = read(ROOT/'development/cells.csv').query('venue==@k')
    stats = read(ROOT/'development/features.csv').query('venue==@k')
    for (s,n),g in early.groupby(['side','fit_days']):
        tab = stats[(stats.side==s)&(stats.fit_days==n)]
        t = g.sort_values('mask')
        contributions(tab,t.acc.values,t.brier.values)
    return dict(venue=k,proxy_obs=len(f),summary=len(summary),features=len(factors),
                early_factors=len(stats),future_checks=len(checks))


if __name__=='__main__':
    check('LOCK','ROLL','BARS','EARLY')
    with ProcessPoolExecutor(2) as pool:
        report = pd.DataFrame(pool.map(audit,['bn','okx']))
    report.to_csv(Path(sys.argv[1]),index=False)
    print(report)
