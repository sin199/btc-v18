"""Post hoc diagnostic. Paired 30-day uncertainty of the prespecified mechanism contrast."""
from forecast_response import HERE, read, np, pd, verify, sys, Path


def evaluate():
    verify('ACTIONS','RESULTS')
    scores = read(HERE/'results/pool_grade.csv.gz')
    pool = read(HERE/'predictions/pool.csv.gz').merge(scores,on=['venue','t'],validate='1:1')
    matched = read(HERE/'results/matched.csv')
    main = pool[pool.year.between(2022,2025)]
    for k in ['bn','okx']:
        q = main[main.venue==k]
        ids = ['year','day','side','size45','wide15']
        cells = q.groupby(ids+['stall']).correct89.agg(['sum','size']).unstack().dropna()
        keep = cells['size'].min(axis=1)
        hits = (cells['sum']/cells['size']).mul(keep,axis=0)
        hits.columns = ['other','stall']
        hits['n'] = keep
        index = pd.MultiIndex.from_product([range(2022,2026),range(275,635,30)],names=ids[:2])
        draws = np.random.default_rng(2323).integers(len(index),size=(10000,len(index)))
        gaps = {}
        for side in [1,-1]:
            summed = hits.xs(side,level='side').groupby(level=ids[:2]).sum().reindex(index,fill_value=0)
            reference = matched[(matched.venue==k)&(matched.period=='main')&
                                (matched.scheme=='mechanism')&(matched.side==side)].set_index('rule')
            np.testing.assert_allclose(summed.sum(),[reference.expected.other,reference.expected.stall,
                                                    reference.budget.stall],rtol=0,atol=1e-9)
            def difference(a):
                other,stall,n = a.T
                return (stall-other)/n
            reps = difference(summed.values[draws].sum(1))
            point = difference(summed.values.sum(0))
            gaps[side] = point,reps
            lo,hi = np.quantile(reps,[.025,.975])
            yield dict(venue=k,comparison='long' if side==1 else 'short',gap=point,low=lo,high=hi)
        lo,hi = np.quantile(gaps[-1][1]-gaps[1][1],[.025,.975])
        yield dict(venue=k,comparison='short_minus_long',gap=gaps[-1][0]-gaps[1][0],low=lo,high=hi)


if __name__=='__main__':
    pd.DataFrame(evaluate()).to_csv(Path(sys.argv[1]),index=False)
