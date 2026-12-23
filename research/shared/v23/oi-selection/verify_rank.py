"""Independent scalar scores, daily-order decomposition and delayed-price audit of the observed band."""
from math import exp
from audit_market import ROOT,json,read,np,pd,sys,eq,Path
from select_oi import check

BANDS = ['below50','50to90','90to95','95to99','99plus']
YEARS = {'main':(2024,2025),'first':(2024,),'second':(2025,),'recent':(2026,),'extra':(1222,)}


def score(r,h):
    z = [min(5,max(-5,(getattr(r,c)-mu)/sd)) for c,mu,sd in zip(h['cols'],h['mean'],h['sd'])]
    def p(v):
        return 1/(1+exp(-v[0]-sum(a*b for a,b in zip(z,v[1:]))))
    return (p(h['hit'])+p(h['sustained']))/2


def ranking():
    heads = json.loads((ROOT/'locked/models.json').read_text())
    calls,cal = [read(ROOT/'locked'/(key+'.csv.gz')) for key in ['calls','calibration']]
    known = read(ROOT/'ranks/thresholds.csv')
    cut = {}
    for (k,s),f in cal[cal.ready].groupby(['venue','side']):
        z = sorted(score(r,heads[k][f'{s}_full']) for r in f.itertuples())
        levels = [z[(len(z)-1)*q//100+int((len(z)-1)*q%100!=0)] for q in [50,90,95,99]]
        eq(levels,known[(known.venue==k)&(known.side==s)][BANDS[1:]].values[0])
        cut[k,s] = levels
    observed = []
    for k,f in calls[calls.ready].groupby('venue'):
        seen95,seen99 = set(),set()
        for r in f.sort_values('t').itertuples():
            z = score(r,heads[k][f'{r.side}_full'])
            assert abs(z-r.full_score)<1.e-11
            day = (r.t-1)//86400000
            band = sum(z>=x for x in cut[k,r.side])
            assert (band>=3 and day not in seen95)==r.full
            if band>=3:
                seen95.add(day)
            first99 = band==4 and day not in seen99
            if band==4:
                seen99.add(day)
            observed.append((k,r.t,band,first99))
    return pd.DataFrame(observed,columns=['venue','t','band_id','first99'])


def verify_bins(z):
    table = read(ROOT/'ranks/bins.csv')
    for r in table.itertuples():
        use = (z.venue==r.venue)&z.year.isin(YEARS[r.period])&(z.band_id==BANDS.index(r.band))
        if r.side:
            use &= z.side==r.side
        if r.subset=='sent':
            use &= z.full
        f = z[use]
        eq([r.n,r.right,r.accuracy,r.sustained,r.both,r.sustained_rate,r.both_rate],
           [len(f),sum(f.right),f.right.mean(),sum(f.sustained),sum(f.both_sides),f.sustained.mean(),
            f.both_sides.mean()])


def summary(a):
    start,week = 1726531200000,604800000
    n = (1789171200000-start+week-1)//week
    draws = np.random.default_rng(2379).integers(n,size=(10000,n))
    for (k,delay),q in a[a.band_id==4].groupby(['venue','delay']):
        for period in ['main','recent','extra']:
            t = q[q.year.isin(YEARS[period])]
            # The first-99 diagnostic is only a counterfactual on frozen scores, not a new fitted rule.
            for tag,selected in [('all',t),('sent',t[t.full]),('other',t[~t.full]),
                                 ('first99',t[t.first99]),('later_first99',t[t.first99&~t.full])]:
                for side in [0,1,-1]:
                    x = selected[selected.side==side] if side else selected
                    low = high = np.nan
                    if period=='main' and len(x):
                        idx = (x.t.values-1-start)//week
                        size = np.bincount(idx,minlength=n)[draws].sum(1)
                        count = np.bincount(idx,weights=x.right,minlength=n)[draws].sum(1)
                        low,high = np.percentile(count[size>0]/size[size>0],[2.5,97.5])
                    yield dict(venue=k,delay=delay,period=period,clock=tag,side=side,n=len(x),
                        right=sum(x.right),accuracy=x.right.mean(),low=low,high=high,hit5=sum(x.hit5),
                        hit30=sum(x.hit30),sustained=sum(x.sustained),three=sum(x.three),
                        both=sum(x.both_sides),first_right=sum(x.first_right),first_wrong=sum(x.first_wrong),
                        trend5=sum(x.trend5),fade5=sum(x.fade5),trend60=sum(x.trend60),
                        constant_short=sum(x.short),constant_long=sum(x.long))


def run(out):
    check('DATA','LOCK','RESULTS','AUDIT','RANKS')
    f = read(ROOT/'results/ledger.csv.gz')
    order = ranking()
    q = f[f.ready].merge(order,on=['venue','t'],validate='m:1')
    assert len(q)==2*len(order)
    verify_bins(q[q.delay==89])
    alerts = q[(q.band_id==4)&q.full].copy()
    assert alerts.first99.all()
    out.mkdir(exist_ok=False)
    alerts['utc'] = pd.to_datetime(alerts.t,unit='ms',utc=True)
    alerts.to_csv(out/'top_rows.csv',index=False)
    table = pd.DataFrame(summary(q))
    table.to_csv(out/'order.csv',index=False)
    print(table.query("period=='main' and side==0 and (delay==89 or clock=='sent')").round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
