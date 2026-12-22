"""Describe how much the post-score short subgroup depends on individual years."""
from replay import HERE, Path, sys, np, pd, read, pin


def run(out):
    pin('ACTIONS','RESULTS')
    q = read(HERE/'results/ledger.csv.gz').query('year < 2026 and dual == -1')
    totals, split = [], []
    for venue, f in q.groupby('venue'):
        for delay in (15,89):
            lag = 1 if delay==15 else 2
            kept = f[f[f'learn{lag}']].copy()
            later = lag+1
            x = kept.assign(net=kept[f'net{lag}'],
                            stress=kept[f'net{lag}']+kept[f'fee{lag}']-kept[f'cost{lag}'],
                            extra_net=kept[f'net{later}'])
            full = x.net.sum()
            blocks = []
            for y in range(2022,2026):
                g = x[x.year==y]
                other = x[x.year!=y]
                counts = np.zeros((44,2))
                np.add.at(counts,g.week-8,np.column_stack([np.ones(len(g)),g.net]))
                blocks.append(counts)
                split.append(dict(venue=venue,delay=delay,year=y,n=len(g),total=g.net.sum(),
                                  mean=g.net.mean(),stress=g.stress.mean(),remaining=len(other),
                                  remaining_mean=other.net.mean(),later=g.extra_net.mean()))
                assert abs(other.net.sum()+g.net.sum()-full)<1e-8
            rng = np.random.default_rng(2314)
            mass = np.zeros((10000,2))
            for matrix in blocks:
                ids = rng.integers(len(matrix),size=(len(mass),len(matrix)))
                mass += matrix[ids].sum(axis=1)
            valid = mass[:,0]>0
            lo,hi = np.quantile(mass[valid,1]/mass[valid,0],[.025,.975])
            totals.append(dict(venue=venue,delay=delay,n=len(x),mean=x.net.mean(),
                               stress=x.stress.mean(),later=x.extra_net.mean(),
                               low=lo,high=hi,discarded=int(sum(~valid))))
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(totals).to_csv(out/'pooled.csv',index=False)
    pd.DataFrame(split).to_csv(out/'by_year.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
