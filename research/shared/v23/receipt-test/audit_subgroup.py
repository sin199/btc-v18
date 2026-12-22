"""Independently count the changed outcome subgroup and reproduce its block intervals."""
from collections import Counter
from replay import HERE, np, read, pin
from audit_timing import eq


def main():
    pin('ACTIONS','RESULTS')
    q = read(HERE/'results/ledger.csv.gz').query('year < 2026 and dual == -1')
    splits = read(HERE/'subgroup/by_year.csv')
    for rec in read(HERE/'subgroup/pooled.csv').itertuples():
        lag = 1 if rec.delay==15 else 2
        f = q[(q.venue==rec.venue) & q[f'learn{lag}']]
        block = Counter()
        for r in f.itertuples():
            block[r.year,r.week] += getattr(r,f'net{lag}')
        obs = f.groupby(['year','week']).size().to_dict()
        expected = np.zeros((10000,2))
        rng = np.random.default_rng(2314)
        subtotals = splits[(splits.venue==rec.venue)&(splits.delay==rec.delay)]
        for r in subtotals.itertuples():
            current = f[f.year==r.year]
            other = f[f.year!=r.year]
            eq([len(current),current[f'net{lag}'].sum(),len(other),other[f'net{lag}'].mean()],
               [r.n,r.total,r.remaining,r.remaining_mean])
            freq = np.zeros((10000,44),int)
            for col in rng.integers(44,size=freq.shape).T:
                freq[np.arange(len(freq)),col] += 1
            expected[:,0] += freq@np.array([obs.get((r.year,w),0) for w in range(8,52)])
            expected[:,1] += freq@np.array([block[r.year,w] for w in range(8,52)])
        kept = expected[:,0]>0
        assert sum(~kept)==rec.discarded
        eq(np.percentile(expected[kept,1]/expected[kept,0],[2.5,97.5]),[rec.low,rec.high])
        eq([len(f),f[f'net{lag}'].mean(),f[f'net{lag+1}'].mean()],
           [rec.n,rec.mean,rec.later])
    print('Four short-subgroup summaries and intervals verified.')


if __name__=='__main__':
    main()
