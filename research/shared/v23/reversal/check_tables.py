"""Scalar row selection and resampling checks on the two frozen ledgers."""
from freeze import HERE,WAVE,Path,sys,read,pd,np,RULES,check
from audit_timing import eq

WEEK = 604800000


def check_summary(f,w,summary):
    for row in summary.itertuples():
        q = f[f[row.rule]=='sent']
        if row.side:
            q = q[q.side==row.side]
        eligible = w[w.ready&w['valid'+str(row.delay)]]
        if row.side:
            eligible = eligible[eligible.side==row.side]
        keys = set(eligible.wave)
        d = str(row.delay)
        test = set(q.wave[q['early'+d]])
        old = set(f.wave[(f.hour=='sent')&f['early'+d]])&keys
        assert test<=keys
        right = q['gross'+d]>0
        mid1,mid2 = q['mid30'+d]>0,q['mid45'+d]>0
        sustained = mid1&mid2&right
        net = q['net'+d]
        eq([len(q),sum(q.complete),sum(right),right.mean(),sum(sustained),
            sum((mid1|mid2)&~right),sum(q['early'+d]),
            sum(q['early'+d]&sustained&(q['gross'+d]>14)),
            sum(q.touch_min.between(0,11 if d=='89' else 10)),sum(q.touch_min==-1),
            len(test),len(keys),len(keys-test),len(test-old),len(old-test),sum(net>0),
            sum(right&(net<=0)),q['gross'+d].mean(),q['funding'+d].mean(),net.mean(),q['stress'+d].mean()],
           [row.sent,row.priced,row.right,row.accuracy,row.held,row.faded,row.early,row.joint,
            row.fast,row.no_touch,row.waves,row.available,row.missed,row.new,row.lost,
            row.positive,row.right_unpaid,row.gross,row.funding,row.net,row.stress])


def paired(f,start,end,r):
    n = len(range(start,end,WEEK))
    counts = np.zeros((n,7))
    for row in f.itertuples():
        if r.side and row.side!=r.side:
            continue
        j = (row.t-start-1)//WEEK
        if row.combined=='sent':
            counts[j] += [1,row.gross89>0,0,0,row.complete,row.net89 if row.complete else 0,row.joint89]
        if row.hour=='sent':
            counts[j,2:] += [1,row.gross89>0,0,0,0]
    rng = np.random.default_rng(2321)
    sim = np.vstack([counts[rng.integers(n,size=(500,n))].sum(axis=1) for _ in range(20)])
    i,j,k,l,m,p,_ = sim.T
    mask = (i>0)&(k>0)
    left,right = np.percentile(j[i>0]/i[i>0],[2.5,97.5])
    lo,hi = np.percentile(j[mask]/i[mask]-l[mask]/k[mask],[2.5,97.5])
    a,b = np.percentile(p[m>0]/m[m>0],[2.5,97.5])
    sent,correct,total,hits,priced,net,joined = counts.sum(axis=0)
    eq([sent,sum(counts[:,0]>0),correct,correct/sent,left,right,total,hits,
        correct/sent-hits/total,lo,hi,net/priced,a,b,joined,sum(mask)],
       [r.sent,r.weeks,r.right,r.accuracy,r.low,r.high,r.baseline,r.base_right,r.delta,
        r.delta_low,r.delta_high,r.net,r.net_low,r.net_high,r.joint,r.trials])
    assert r.passed==bool(sent>=40 and correct/sent>=.7 and left>.60 and lo>0 and net>0 and joined>0)


def run(out):
    check('ACTIONS','RESULTS')
    ledger = read(HERE/'results/ledger.csv.gz')
    calendar = read(HERE/'results/calendar.csv')
    members = pd.concat([read(WAVE/'results/members.csv.gz'),read(HERE/'results/early_windows.csv.gz')])
    summary = read(HERE/'results/summary.csv')
    intervals = read(HERE/'results/paired.csv')
    log = []
    for (k,period),g in summary.groupby(['venue','period']):
        years = [int(period)] if period.isnumeric() else list(range(2022,2026)) if period=='main' else [2020,2021]
        def select(q):
            return q[(q.venue==k)&q.year.isin(years)]
        f,w,cal = map(select,[ledger,members,calendar])
        assert len(f)==cal.issued.sum() and len(w)==cal.windows.sum()
        check_summary(f,w,g)
        subset = intervals[(intervals.venue==k)&(intervals.period==period)]
        for r in subset.itertuples():
            paired(f,int(cal.begin.min()),int(cal.end.max()),r)
        log.append(dict(venue=k,period=period,rows=len(g),paired=len(subset)))
    pd.DataFrame(log).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
