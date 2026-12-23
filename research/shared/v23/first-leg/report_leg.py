"""Keep unresolved calls in the main denominator and separate clock-matched comparisons."""
from leg import ROOT,read,pd,np,Path,sys,verify,DAY,SPECS,PERIODS
BASE = ['trend5','fade5','trend60','long','short']
COUNT = ['right','wrong','quiet','dual','missing','ever','late_recovery','end_right',
         'lost_by_end','only_end','after_wrong','lead10',*BASE]


def resampling():
    cal = read(ROOT.parent/'reversal/results/calendar.csv')
    q = cal[cal.year.isin([2024,2025])]
    begin = int(q.begin.min())
    n = int((q.end.max()-begin+7*DAY-1)//(7*DAY))
    draws = np.random.default_rng(2378).integers(n,size=(10000,n))
    return begin,np.array([np.bincount(a,minlength=n) for a in draws])


def bands(f,start,draws):
    ix = (f.t.values-1-start)//(7*DAY)
    assert (ix>=0).all() and (ix<draws.shape[1]).all()
    mat = np.zeros((draws.shape[1],7))
    np.add.at(mat,ix,np.c_[np.ones(len(ix)),f[['right',*BASE]].values])
    totals = draws@mat
    totals = totals[totals[:,0]>0]
    rates = totals[:,1:]/totals[:,:1]
    lo,hi = np.quantile(rates[:,0],[.025,.975])
    row = dict(draws=len(totals),weeks=len(set(ix)),low=lo,high=hi)
    for i,tag in enumerate(BASE,1):
        l,h = np.quantile(rates[:,0]-rates[:,i],[.025,.975])
        row.update({tag+'_delta':f.right.mean()-f[tag].mean(),tag+'_low':l,tag+'_high':h})
    return row


def summarize(a,x,side):
    f = a[a.side==side] if side else a
    count = {c:int(f[c].sum()) for c in COUNT}
    seen = sum(f.right|f.wrong)
    priced = len(f)-count['missing']
    possible = int((x.rise.sum() if side>=0 else 0)+(x.fall.sum() if side<=0 else 0))
    known = f[f.right]
    caught = known.wave.nunique()
    assert caught<=possible
    def frac(n,d):
        return n/d if d else np.nan
    rec = dict(n=len(f),priced=priced,**count,accuracy=frac(count['right'],len(f)),
               resolved=seen,conditional=frac(count['right'],seen),chance=frac(seen*.5,len(f)),
               median_wait=known.wait.median() if len(known) else np.nan,
               waves=possible,caught=caught,missed=possible-caught,
               early_waves=known.wave[known.lead10].nunique())
    return rec,f


def run(out):
    verify('LOCK','LABELS')
    f = read(ROOT/'graded/ledger.csv.gz')
    markets = read(ROOT/'graded/market.csv')
    stats,paired = [],[]
    boot = resampling()
    for (k,model,delay,bp),g in f.groupby(['venue','model','delay','bp']):
        for period,years in PERIODS.items():
            z = g[g.year.isin(years)]
            ref = markets[(markets.venue==k)&(markets.delay==delay)&
                          (markets.bp==bp)&markets.year.isin(years)]
            assert len(ref)==len(years)
            for s in [0,1,-1]:
                ids = dict(venue=k,model=model,period=period,delay=delay,bp=bp,side=s)
                row,a = summarize(z,ref,s)
                stats.append(dict(**ids,**row))
                if (period,delay,bp)==('main',89,20):
                    limits = bands(a,*boot)
                    passed = ((row['n']>=40 and row['accuracy']>=.7 and limits['low']>.6) if s
                            else min(limits['trend5_low'],limits['fade5_low'])>0)
                    paired.append(dict(**ids,n=row['n'],right=row['right'],accuracy=row['accuracy'],
                                       **limits,passed=passed))
    out.mkdir(exist_ok=False)
    pd.DataFrame(stats).to_csv(out/'summary.csv',index=False)
    table = pd.DataFrame(paired)
    table.to_csv(out/'paired.csv',index=False)
    test = table[table.model=='leg']
    assert len(test)==6
    verdict = 'candidate' if test.passed.all() else 'failed'
    (out/'decision.txt').write_text(verdict+'\n')
    print(table[['venue','model','side','n','right','accuracy','low','high','passed']].round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
