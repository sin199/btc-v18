"""Only score purged folds wholly before the 540-day training boundary."""
from models import (base,read,development,pd,estimate,scores,rank,compare,attribution,
                    TAPE,DAY,Path,sys,check,ProcessPoolExecutor)


def inspect(venue):
    a = development(venue,read(base.OLD/'data/metrics.csv.gz').set_index('t'))
    rows,details = [],[]
    for side in [1,-1]:
        q = a[a.side==side]
        for cut in [180,270,360]:
            start,end = cut+90,cut+180
            fit = q[q.ok&(q.bar+12<288*cut)]
            x = q[(q.ix>=cut)&(q.bar+12<288*end)]
            test = x.ix>=start
            heads = estimate(fit)
            assert max(h['mature'] for h in heads.values())<x.t.min()
            sc,p = scores(x,heads)
            flags,_ = rank(x,sc,start,end)
            results = compare(x[test],flags[test],p[test])
            k = dict(venue=venue,side=side,fit_days=cut,
                     start=str(pd.Timestamp(TAPE[start]*DAY,unit='ms').date()),
                     finish=str(pd.Timestamp(TAPE[end-1]*DAY,unit='ms').date()))
            rows.append(results.assign(**k))
            details.extend(dict(**k,**r) for r in attribution(fit,results,x[test],heads))
    return pd.concat(rows),details


if __name__=='__main__':
    check()
    with ProcessPoolExecutor(2) as pool:
        parts = list(pool.map(inspect,['bn','okx']))
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    pd.concat([r for r,_ in parts]).to_csv(out/'cells.csv',index=False)
    f = pd.DataFrame([x for _,s in parts for x in s])
    f.to_csv(out/'features.csv',index=False)
    print(f.groupby(['venue','side','feature'])[['hit_coef','mean_z','sd_ratio','brier_change','lift','marginal_acc']].mean().round(5).to_string())
