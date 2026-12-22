"""Exploratory after scoring. A full-block quota uses future counts and is never a forecast."""
from markets import Path, sys, HERE, np, pd, verify, read


def pick(scores, count):
    # Full 30-day order is unknown when an alert arrives. Earlier timestamp breaks ties.
    side = np.full(len(scores), -1)
    side[np.argsort(-np.asarray(scores), kind='stable')[:count]] = 1
    assert sum(side == 1) == count
    return side


def run(out):
    verify('FORECASTS', 'RESULTS')
    g = read(HERE/'results/alerts.csv.gz')
    cells = []
    for (k, y, day), q in g.groupby(['venue', 'year', 'block']):
        assert q.t.is_monotonic_increasing and q.t.is_unique
        comparisons = [('dual', 'equal')]
        if k == 'okx' and y == 2026:
            comparisons.append(('raw', 'bn_raw'))
        for a, b in comparisons:
            for quota in (a, b):
                n = sum(q[quota] == 1)
                for rank in (a, b):
                    score = q[rank+'_score'].values
                    s = pick(score, n)
                    if rank == quota:
                        np.testing.assert_array_equal(s, q[quota].values)
                    # Separate ordinal check with price-independent tie handling.
                    order = np.array([1+sum(score > v)+sum(score[:i] == v)
                                      for i, v in enumerate(score)])
                    np.testing.assert_array_equal(s == 1, order <= n)
                    active = q.eligible15.ne(0)
                    cells.append(dict(venue=k, year=y, block=day, quota=quota, rank=rank,
                        n=len(q), longs=n, changed=sum(s != q[quota]),
                        eligible_changed=sum(active & (s != q[quota])),
                        up_hit=sum((s == 1) & q.eligible15.eq(1)),
                        down_hit=sum((s == -1) & q.eligible15.eq(-1)),
                        hit89=sum(s == q.eligible89)))
    pd.DataFrame(cells).to_csv(out, index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
