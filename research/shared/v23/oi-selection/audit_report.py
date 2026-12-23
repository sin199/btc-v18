"""Independent count, block resampling, and recording what changed between the two selectors."""
from collections import Counter
from fractions import Fraction
from audit_market import ROOT,np,pd,eq,read,Path,sys
from select_oi import check

DATES = {'main':(2024,2025),'first':(2024,),'second':(2025,),'recent':(2026,),'extra':(1222,)}
BASE = ('trend5','fade5','trend60','long','short')
COUNTS = ('right','flat','missing','hit5','hit30','majority','sustained','three','both_sides',
          'first_right','first_wrong','dual','quiet',*BASE)


def stratum(a):
    return a.year,(a.j-79200)//25920,a.side


def ratio(x,n):
    return x/n if n else np.nan


def totals(rows,r):
    g = [a for y in DATES[r.period] for a in rows[r.venue,y,r.delay] if r.side in (0,a.side)]
    retained = [a for a in g if r.model=='raw' or getattr(a,r.model)]
    withheld = [a for a in g if r.model!='raw' and not getattr(a,r.model)]
    eq([r.n,r.raw,r.coverage],[len(retained),len(g),ratio(len(retained),len(g))])
    eq([getattr(r,name) for name in COUNTS],[sum(getattr(a,name) for a in retained) for name in COUNTS])
    missed = sum(a.right for a in withheld)
    eq([r.lost_right,r.lost_sustained,r.removed_not_right,r.withheld_accuracy],
       [missed,sum(a.sustained for a in withheld),len(withheld)-missed,ratio(missed,len(withheld))])
    eq([r.accuracy,r.mean_minutes],[ratio(r.right,r.n),
        ratio(sum(a.minutes for a in retained if not a.missing),r.n-r.missing)])
    if r.model in ('price','full','stale'):
        size = Counter(stratum(a) for a in g if a.ready)
        quota = Counter(stratum(a) for a in retained)
        rights = Counter(stratum(a) for a in g if a.ready and a.right)
        expected = float(sum(Fraction(rights[b]*n,size[b]) for b,n in quota.items()))
        eq([r.matched_right,r.matched_accuracy,r.same_price,r.changed_correct],
           [expected,ratio(expected,r.n),sum(a.price for a in retained),
            sum(a.right and not a.price for a in retained)])
        excluded = [a for a in withheld if a.ready]
        eq(r.ready_withheld_accuracy,ratio(sum(a.right for a in excluded),len(excluded)))


def bands(rows,r):
    g = [a for y in (2024,2025) for a in rows[r.venue,y,89] if a.ready and r.side in (0,a.side)]
    group_size = Counter(map(stratum,g))
    count = Counter(stratum(a) for a in g if a.full)
    week = 604800000
    start = 1726531200000
    n = (1789171200000-start+week-1)//week
    data = np.zeros((n,11))
    for a in g:
        i = (a.t-1-start)//week
        w = count[stratum(a)]/group_size[stratum(a)]
        data[i] += [a.full,a.full and a.right,a.price,a.price and a.right,w,w*a.right,
                    *[a.full and getattr(a,key) for key in BASE]]
    rng = np.random.default_rng(2379)
    samples = np.concatenate([data[rng.integers(n,size=(200,n))].sum(1) for _ in range(50)])
    all_rows = np.vstack([data.sum(0),samples])
    def band(z):
        return np.percentile(z[np.isfinite(z)],[2.5,97.5])
    with np.errstate(invalid='ignore'):
        acc = all_rows[:,1]/all_rows[:,0]
        eq([r.n,r.right,r.accuracy,r.weeks,r.draws,r.low,r.high],
           [*data.sum(0)[:2],acc[0],sum(data[:,0]>0),sum(samples[:,0]>0),*band(acc[1:])])
        for key,i,j in [('price',3,2),('matched',5,4)]+[(s,i,0) for i,s in enumerate(BASE,6)]:
            base = all_rows[:,i]/all_rows[:,j]
            diff = acc-base
            eq([getattr(r,key+tag) for tag in ('','_delta','_low','_high')],
               [base[0],diff[0],*band(diff[1:])])
    agree = (r.n>=40 and r.right*10>=r.n*7 and r.low>.6 if r.side else
             min(r.price_low,r.matched_low)>0)
    assert agree==r.passed


def change(f):
    for (venue,delay),g in f[f.year.isin([2024,2025])].groupby(['venue','delay']):
        for s in (0,1,-1):
            q = g if not s else g[g.side==s]
            for tag,mask in [('both',q.full&q.price),('full_only',q.full&~q.price),
                             ('price_only',q.price&~q.full),('neither_ready',~q.full&~q.price&q.ready),
                             ('missing_inputs',~q.ready)]:
                a = q[mask]
                yield dict(venue=venue,delay=delay,side=s,group=tag,n=len(a),right=sum(a.right),
                           accuracy=a.right.mean(),sustained=sum(a.sustained),first_right=sum(a.first_right),
                           majority=sum(a.majority),both_sides=sum(a.both_sides),wrong_first=sum(a.first_wrong))


def run(out):
    check('DATA','LOCK','RESULTS')
    f = read(ROOT/'results/ledger.csv.gz')
    rows = {key:list(q.itertuples()) for key,q in f.groupby(['venue','year','delay'])}
    summary = read(ROOT/'results/summary.csv')
    paired = read(ROOT/'results/paired.csv')
    for r in summary.itertuples():
        totals(rows,r)
    for r in paired.itertuples():
        bands(rows,r)
    verdict = 'candidate' if all(paired.passed) else 'failed'
    assert (ROOT/'results/verdict.txt').read_text().strip()==verdict
    pd.DataFrame([dict(ledger=len(f),summary=len(summary),paired=len(paired),verdict=verdict)]).to_csv(
        out/'reports.csv',index=False)
    outliers = pd.DataFrame(change(f))
    outliers.to_csv(out/'selection.csv',index=False)
    print(outliers[(outliers.delay==89)&(outliers.side==0)].round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
