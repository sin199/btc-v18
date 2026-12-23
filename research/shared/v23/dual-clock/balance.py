"""Supplement registered only after seeing the unlabelled route counts."""
from dual import ROOT, check, read, base, np, pd, Path, sys, MIN


def run(out):
    check('LOCK')
    a = read(ROOT/'locked/candidates.csv.gz')
    days = base.days()
    cuts = []
    for venue,f in a.groupby('venue'):
        p = f.copy()
        p['balanced_cut'] = np.inf
        for _,g in f.groupby(['route','side']):
            m = g.groupby('day').score.max().reindex(days).fillna(-np.inf)
            threshold = pd.Series(base.rolling(m.values,18),index=days[90:])
            p.loc[g.index,'balanced_cut'] = g.day.map(threshold).fillna(np.inf)
        ids,last,seen = [],-30*MIN,set()
        for r in p[p.score>=p.balanced_cut].itertuples():
            if (r.day,r.side) not in seen and r.t-last>=30*MIN:
                seen.add((r.day,r.side))
                ids.append(r.Index)
                last = r.t
        cuts.append(p.loc[ids])
    out.mkdir(exist_ok=False)
    g = pd.concat(cuts,ignore_index=True)
    assert (g.year!=2023).all() and not g.duplicated(['venue','day','side']).any()
    g.to_csv(out/'balanced.csv',index=False)
    print(g.groupby(['venue','year','route','side']).size().unstack())


if __name__=='__main__':
    run(Path(sys.argv[1]))
