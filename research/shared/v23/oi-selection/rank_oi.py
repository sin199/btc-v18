"""Post-result reliability check of the existing full score. No new clocks or fitting."""
from math import ceil
from bisect import bisect_right
from select_oi import HERE,read,predict,check,sys,json,Path,pd,np,PERIODS

NAMES = ['below50','50to90','90to95','95to99','99plus']


def classify():
    models = json.loads((HERE/'locked/models.json').read_text())
    cal = read(HERE/'locked/calibration.csv.gz')
    calls = read(HERE/'locked/calls.csv.gz')
    grade = read(HERE/'results/ledger.csv.gz')
    keys = ['venue','side','year','t','j','full','ready']
    a = grade[grade.delay==89].merge(calls[keys+['full_score','full_pass']],on=keys,validate='1:1')
    assert len(a)==len(calls)
    a = a[a.ready].copy()
    boundaries = []
    for (k,s),g in a.groupby(['venue','side']):
        c = cal[cal.ready&(cal.venue==k)&(cal.side==s)]
        head = models[k][str(s)+'_full']
        p = predict(c,head)
        cuts = np.quantile(p,[.50,.90,.95,.99],method='higher')
        ordered = sorted(p)
        assert np.allclose(cuts,[ordered[ceil(n*(len(p)-1)/100)] for n in (50,90,95,99)],
                           rtol=0,atol=1e-12)
        assert np.isclose(cuts[2],head['cutoff'],rtol=0,atol=1.e-12)
        ranks = np.digitize(g.full_score,cuts,right=False)
        assert np.array_equal(ranks>=3,g.full_pass.values)
        assert np.array_equal(ranks,[bisect_right(cuts,z) for z in g.full_score])
        a.loc[g.index,'rank_id'] = ranks
        boundaries.append(dict(venue=k,side=s,n=len(c),**dict(zip(NAMES[1:],cuts))))
    assert a.rank_id.notna().all()
    return a,pd.DataFrame(boundaries)


def run(out):
    check('DATA','LOCK','RESULTS','AUDIT')
    a,thresholds = classify()
    rows = []
    for k,x in a.groupby('venue'):
        for period,years in PERIODS.items():
            z = x[x.year.isin(years)]
            for s in (0,1,-1):
                sub = z if not s else z[z.side==s]
                for tag,q in [('ready',sub),('sent',sub[sub.full])]:
                    bins = []
                    for rank,name in enumerate(NAMES):
                        f = q[q.rank_id==rank]
                        bins.append(dict(venue=k,period=period,side=s,subset=tag,band=name,
                                         n=len(f),right=sum(f.right),accuracy=f.right.mean(),
                                         sustained=sum(f.sustained),sustained_rate=f.sustained.mean(),
                                         both=sum(f.both_sides),both_rate=f.both_sides.mean()))
                    for field,key in [('n',None),('right','right'),('sustained','sustained'),('both','both_sides')]:
                        assert sum(r[field] for r in bins)==(len(q) if key is None else sum(q[key]))
                    rows.extend(bins)
    out.mkdir(exist_ok=False)
    thresholds.to_csv(out/'thresholds.csv',index=False)
    summary = pd.DataFrame(rows)
    summary.to_csv(out/'bins.csv',index=False)
    print(summary.query("period=='main' and side==0 and n>0").round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
