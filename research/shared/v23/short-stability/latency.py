"""Post-score sensitivity only. Pair clocks for each locked alert without reselecting."""
from pathlib import Path
import sys
import pandas as pd

ROOT = Path(__file__).resolve().parent
WINDOWS = {'spring':[2023], 'main':[2024,2025], 'first':[2024], 'second':[2025],
           'recent':[2026], 'tail':[1222]}


def paired():
    for path,tag in [('results','gate'), ('supplemental','blend')]:
        df = pd.read_csv(ROOT/path/'ledger.csv')
        assert not df.duplicated(['t','delay']).any() and set(df.delay)=={15,89}
        assert df.groupby('t').size().eq(2).all()
        assert df.groupby('t')[[tag,'m0','side','year']].nunique().eq(1).all().all()
        for period,years in WINDOWS.items():
            f = df[df.year.isin(years)]
            if f.empty:
                assert tag=='blend' and period=='spring'
                continue
            for side in [0,1,-1]:
                q = f if not side else f[f.side==side]
                for group,active in [('all',q[tag]),('price20',q.m0),('added',~q.m0),('lost',~q[tag])]:
                    z = q[active]
                    assert (z[tag]|z.m0).all()
                    a = z.pivot(index='t',columns='delay',values='right').reindex(columns=[15,89])
                    assert not a.isna().any().any()
                    x,y = a[15].to_numpy(bool),a[89].to_numpy(bool)
                    yield dict(method=tag,period=period,side=side,group=group,n=len(x),
                               both=sum(x&y),only15=sum(x&~y),only89=sum(~x&y),neither=sum(~x&~y),
                               unavailable=z.loc[z.unavailable,'t'].nunique())


if __name__=='__main__':
    out = pd.DataFrame(paired())
    assert out[['both','only15','only89','neither']].sum(axis=1).equals(out.n)
    out.to_csv(sys.argv[1],index=False,mode='x')
