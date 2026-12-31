"""Post-score arithmetic bounds only. Never emits an oracle direction or selected times."""
import sys
from pathlib import Path
import pandas as pd


def bound(ledger):
    rows = []
    for lag, z in ledger.groupby('lag'):
        hits = z.pivot(index='t', columns='model', values='hit').astype(bool)
        sides = z.pivot(index='t', columns='model', values='side')
        counts = z.groupby('t').actual
        assert counts.nunique().eq(1).all()
        actual = counts.first()
        assert hits.equals(sides.eq(actual, axis=0))
        n = len(hits)
        assert n == 614
        for group in [('X',), ('X', 'G'), ('X', 'G', 'P', 'D1', 'F')]:
            same = sides[list(group)].nunique(axis=1) == 1
            ceiling = hits[list(group)].any(axis=1).sum()
            # Check via the complement: unanimous mistakes plus unresolved flats.
            impossible = (same & ~hits.X) | actual.eq(0)
            assert n-ceiling == impossible.sum()
            for keep in ([n, 480] if len(group) == 1 else [n]):
                target = (7*keep+9)//10
                rows.append(dict(lag=lag, models='+'.join(group), n=n, kept=keep,
                                 rejected=n-keep, eligible_hits=int(ceiling),
                                 max_rate=min(keep, ceiling)/keep, target=target,
                                 margin=int(ceiling)-target,
                                 unanimous=int(same.sum())))
    return pd.DataFrame(rows)


if __name__ == '__main__':
    bound(pd.read_csv(Path(sys.argv[1])/'paths.csv')).to_csv(sys.argv[2], index=False, mode='x')
