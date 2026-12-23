"""Descriptive paired comparison of the same alert at two simulated latencies."""
from dual import ROOT,Path,sys,pd,read,PERIODS,check


def compare(rows):
    out = []
    for method,g in rows.groupby('method'):
        for period,years in PERIODS.items():
            f = g[g.year.isin(years)]
            for s in [0,1,-1]:
                a = f[f.side==s] if s else f
                early = a[a.delay==15].set_index('t').sort_index()
                late = a[a.delay==89].set_index('t').sort_index()
                assert early.index.equals(late.index) and (early.side==late.side).all()
                good = ~early.unavailable&~late.unavailable
                e,l = early.right,late.right
                both = (e&l).sum()
                lost = (e&~l&good).sum()
                gain = (~e&l&good).sum()
                neither = (~e&~l&good).sum()
                assert both+lost+gain+neither==sum(good)
                drift = ((late.entry_px-early.entry_px)*early.side*10000/early.entry_px)[good]
                out.append(dict(method=method,period=period,side=s,n=len(early),missing=sum(~good),
                                correct_both=both,correct_15_only=lost,correct_89_only=gain,
                                neither=neither,signed_drift_bp=drift.mean(),median_drift_bp=drift.median()))
    return pd.DataFrame(out)


if __name__=='__main__':
    check('RESULTS')
    f = read(ROOT/'results/ledger.csv')
    t = compare(f)
    t.to_csv(Path(sys.argv[1]),index=False)
    print(t.query("period=='main'").round(3).to_string(index=False))
