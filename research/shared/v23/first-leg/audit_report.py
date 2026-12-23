"""Separate ledgers, denominator checks, and percentile computation. Descriptive delivery comparison."""
from collections import Counter
from math import ceil
from leg import ROOT,PREVIOUS,Path,verify,sys,read,pd,np

YEARS = {'main':[2024,2025],'first':[2024],'second':[2025],'recent':[2026],'extra':[1222]}
BASE = ('trend5','fade5','trend60','long','short')


def eq(a,b):
    np.testing.assert_allclose(a,b,rtol=0,atol=1e-11,equal_nan=True)


def subset(f,r):
    return [a for a in f if a.model==r.model and a.venue==r.venue and a.year in YEARS[r.period]
            and a.bp==r.bp and a.delay==r.delay and r.side in (0,a.side)]


def summary(f):
    ref = list(read(ROOT/'graded/market.csv').itertuples())
    stats = read(ROOT/'results/summary.csv')
    for r in stats.itertuples():
        q = subset(f,r)
        assert len(q)==r.n
        count = Counter(a.side*a.actual for a in q)
        win,loss = count[1],count[-1]
        resolved = win+loss
        eq([r.right,r.wrong,r.quiet,r.dual,r.missing,r.resolved,r.priced],
           [win,loss,count[0],count[2]+count[-2],count[99]+count[-99],resolved,len(q)-count[99]-count[-99]])
        def divide(a,b):
            return a/b if b else np.nan
        eq([r.accuracy,r.conditional,r.chance],
           [divide(win,len(q)),divide(win,resolved),divide(resolved,2*len(q))])
        for key in ('ever','late_recovery','end_right','lost_by_end','only_end','after_wrong','lead10',*BASE):
            assert getattr(r,key)==sum(getattr(a,key) for a in q)
        wins = [a for a in q if a.actual==a.side]
        captured = set(a.wave for a in wins)
        earlier = set(a.wave for a in wins if a.lead10)
        w = [z for z in ref if z.venue==r.venue and z.delay==r.delay and z.bp==r.bp and z.year in YEARS[r.period]]
        possible = sum((z.rise if r.side!=-1 else 0)+(z.fall if r.side!=1 else 0) for z in w)
        eq([r.waves,r.caught,r.early_waves,r.missed,r.median_wait],[possible,len(captured),len(earlier),
            possible-len(captured),np.median([a.wait for a in wins]) if wins else np.nan])
    return len(stats)


def bands(f):
    bands = read(ROOT/'results/paired.csv')
    start = 1726531200000
    week = 7*86400000
    n = ceil((1789171200000-start)/week)
    decisions = []
    for r in bands.itertuples():
        q = subset(f,r)
        weekly = np.zeros((n,7))
        for a in q:
            weekly[(a.t-1-start)//week] += [1,int(a.actual==a.side),*[int(getattr(a,k)) for k in BASE]]
        rng = np.random.default_rng(2378)
        trials = np.concatenate([weekly[rng.integers(n,size=(250,n))].sum(axis=1) for _ in range(40)])
        trial = trials[trials[:,0]>0]
        acc = trial[:,1]/trial[:,0]
        eq([r.n,r.right,r.accuracy,r.weeks,r.draws,r.low,r.high],
           [len(q),sum(a.right for a in q),sum(a.right for a in q)/len(q),
            sum(weekly[:,0]>0),len(trial),*np.percentile(acc,[2.5,97.5])])
        for i,key in enumerate(BASE,2):
            eq([getattr(r,key+name) for name in ('_delta','_low','_high')],
               [(weekly[:,1]-weekly[:,i]).sum()/len(q),*np.percentile(acc-trial[:,i]/trial[:,0],[2.5,97.5])])
        ok = ((r.trend5_low>0 and r.fade5_low>0) if r.side==0 else
              (10*r.right>=7*r.n and r.n>=40 and r.low>.60))
        assert r.passed==ok
        if r.model=='leg':
            decisions.append(ok)
    expected = 'candidate' if all(decisions) else 'failed'
    assert len(decisions)==6 and expected==(ROOT/'results/decision.txt').read_text().strip()
    return len(bands),expected


def timing(f):
    previous = read(PREVIOUS/'round2/summary.csv')
    rows = []
    for k in ['bn','okx']:
        for name in ['leg','prior']:
            a = [r for r in f if r.venue==k and r.model==name and r.year in (2024,2025) and r.bp==20]
            early,late = [{r.t:r for r in a if r.delay==lag} for lag in (15,89)]
            assert set(early)==set(late) and len(early)*2==len(a)
            transitions = Counter((early[t].right,late[t].right) for t in early)
            n = len(late)
            s = sum(r.right for r in late.values())
            tests = sum(r.right or r.wrong for r in late.values())
            target = (n*7+9)//10
            for d,z in [(15,early),(89,late)]:
                if name=='prior':
                    ref = previous.query("venue==@k and method=='strict' and period=='main' and clock=='0h' and side==0 and delay==@d")
                    eq([n,sum(r.end_right for r in z.values())],[ref.n.item(),ref.right.item()])
            rows.append(dict(venue=k,model=name,n=n,both_right=transitions[True,True],
                             early_only=transitions[True,False],late_only=transitions[False,True],
                             neither=transitions[False,False],resolved=tests,target=target,shortfall=target-s,
                             share_of_resolved_needed=target/tests,
                             opposite_first=sum(early[t].actual==-late[t].actual and
                                                abs(early[t].actual)==1 for t in early)))
    return pd.DataFrame(rows)


if __name__=='__main__':
    verify('LOCK','LABELS','RESULTS')
    dest = Path(sys.argv[1])
    ledger = list(read(ROOT/'graded/ledger.csv.gz').itertuples())
    n = summary(ledger)
    m,decision = bands(ledger)
    paired = timing(ledger)
    paired.to_csv(dest/'delivery.csv',index=False)
    print(paired.to_string(index=False))
    pd.DataFrame([dict(graded=len(ledger),groups=n,intervals=m,decision=decision)]).to_csv(
        dest/'reports.csv',index=False)
