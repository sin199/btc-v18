"""Independent aggregation and additional payoff diagnostic for the locked away baseline."""
from audit_approach import HERE, REV, old, np, pd, read, eq, check, Path, sys


def summary(subset,windows,table):
    for row in table.itertuples():
        a = subset[subset.line==row.line]
        if row.side:
            a = a[a.side==row.side]
        if row.kind!='all':
            a = a[a.reason==row.kind]
        d = str(row.delay)
        w = windows[windows.ready&windows['valid'+d]]
        if row.side:
            w = w[w.side==row.side]
        waves = set(w.wave)
        hits = set(a.wave[a['early'+d]])
        assert hits<=waves
        g,net = a['gross'+d],a['net'+d]
        right = g>0
        held = right&(a['mid30'+d]>0)&(a['mid45'+d]>0)
        eq([len(a),g.count(),sum(right),len(a)-sum(right),right.mean(),sum(held),
            sum(held&(g>14)&a['early'+d]),len(waves),len(hits),len(waves-hits),
            sum(net>0),g.mean(),a['funding'+d].mean(),net.mean(),a['stress'+d].mean(),
            g.count()-sum(a['untouched'+d]),sum(right&a['clear'+d]),
            sum(g*a.side*a.u>0),sum(g*a.side*a.u<0),sum(g*a.side*a.hour>0)],
           [row.sent,row.priced,row.right,row.wrong,row.accuracy,row.held,row.joint,
            row.available,row.caught,row.missed,row.positive,row.gross,row.fund,row.net,row.stress,
            row.touched,row.clear_right,row.toward,row.away,row.hour])


def match(f,table):
    bins = pd.DataFrame(dict(year=f.year,period=(f.day-275)//90,side=f.side,
                             block=(f.t-1)//28800000%3,near=f.near),index=f.index)
    start = f.line.eq('prior')
    counts = pd.DataFrame(dict(prior=start,midpoint=~start)).groupby(
        [bins[n] for n in bins]).transform('sum')
    common = counts.min(axis=1)
    for row in table.itertuples():
        mask = f.line.eq(row.line)
        if row.side:
            mask &= f.side==row.side
        weight = common[mask]/counts.loc[mask,row.line]
        wanted = np.dot(weight,f.correct89[mask])
        eq([sum(mask),weight.sum(),sum(mask)-weight.sum(),len(bins[mask&(common>0)].drop_duplicates()),
            wanted,wanted/weight.sum() if weight.sum() else np.nan],
           [row.count,row.common,row.discard,row.strata,row.expected,row.accuracy])


def pair(f,clocks,table):
    begin = int(clocks.begin.min())
    n = len(range(begin,int(clocks.end.max()),604800000))
    for row in table.itertuples():
        q = f[f.line=='prior']
        if row.side:
            q = q[q.side==row.side]
        points = pd.DataFrame(dict(n=np.ones(len(q)),ok=q.gross89>0,approach=q.u*q.side*q.gross89>0,
                                   reverse=q.u*q.side*q.gross89<0,trend=q.hour*q.side*q.gross89>0))
        weekly = points.groupby((q.t-1-begin)//604800000).sum().reindex(range(n),fill_value=0).values
        generator = np.random.default_rng(2301)
        sums = np.vstack([weekly[generator.integers(n,size=(200,n))].sum(1) for _ in range(50)])
        sums = sums[sums[:,0]>0]
        rates = sums[:,1:]/sums[:,0,None]
        acc = points.ok.mean()
        eq([len(q),sum(weekly[:,0]>0),len(sums),acc,*np.quantile(rates[:,0],[.025,.975]),q.joint89.sum(),q.net89.mean()],
           [row.sent,row.weeks,row.draws,row.accuracy,row.low,row.high,row.joint,row.net])
        for i,name in enumerate(['toward','away','hour'],1):
            value = points.iloc[:,i+1].mean()
            eq([value,acc-value,*np.quantile(rates[:,0]-rates[:,i],[.025,.975])],
               [getattr(row,name+suffix) for suffix in ['','_delta','_low','_high']])
        assert row.pass_gate==(len(q)>=40 and acc>=.70 and row.low>.60 and row.net>0 and row.joint>0
                               and min(row.toward_low,row.away_low,row.hour_low)>0)


def payoff(f,venue,period):
    # Post hoc cost breakdown only. Every baseline side is the actual direction of the baseline.
    for line in ['prior','midpoint']:
        data = f[f.line==line]
        for side in [0,1,-1]:
            a = data[data.u==-side] if side else data
            direction = -a.u
            ratio = a.exit/a.entry89
            gross = (10000*direction*(ratio-1)).where(a.complete)
            eq(gross,-a.gross89*a.side*a.u)
            funding = direction*a.side*a.funding89
            net = gross-funding-7*(1+ratio)
            eq(net,a.net89+(direction*a.side-1)*(a.gross89-a.funding89))
            assert sum(gross>0)==sum(a.away89)
            yield dict(venue=venue,period=period,line=line,side=side,n=len(a),priced=gross.count(),
                       correct=int(sum(gross>0)),accuracy=(gross>0).mean(),avg_gain=gross[gross>0].mean(),
                       avg_loss=gross[gross<0].mean(),gross=gross.mean(),positive=int(sum(net>0)),net=net.mean(),
                       stress=(net-8*(1+ratio)).mean())


def run(out):
    check('DECISIONS','RESULTS')
    results = HERE/'results'
    f = read(results/'ledger.csv.gz')
    w = pd.concat([read(REV/'results/early_windows.csv.gz'),read(old.WAVE/'results/members.csv.gz')])
    cal = read(REV/'results/calendar.csv')
    s,p,m = [read(results/(n+'.csv')) for n in ['summary','paired','matched']]
    extra = []
    for (venue,period),rows in s.groupby(['venue','period']):
        years = {'earlier':[2022,2023],'late':[2024,2025],'four':[2022,2023,2024,2025],
                 'old':[2020,2021]}.get(period)
        if years is None:
            years = [int(period)]
        def part(frame):
            return frame[(frame.venue==venue)&frame.year.isin(years)]
        def table(frame):
            return frame[(frame.venue==venue)&(frame.period==period)]
        q = part(f)
        summary(q,part(w),rows)
        if not table(p).empty:
            pair(q,part(cal),table(p))
            match(q,table(m))
        extra.extend(payoff(q,venue,period))
    print('verified',len(s),len(p),len(m))
    pd.DataFrame(extra).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
