"""Recompute all reports and show which large moves were suppressed, without changing any calls."""
from replay_audit import pd,np,read,eq,HERE,FIRST,old,pin,Path,sys
from freeze_risk import REV

RULES = ['base','quiet','regime','direction','guard','stale','receipt']


def summaries(f,w,s,away,cancel):
    for row in s.itertuples():
        d = str(row.delay)
        subset = f if not row.side else f[f.side==row.side]
        a = subset[subset[row.rule]]
        avail = w[w.ready&w['valid'+d]]
        universe = set(avail.wave if not row.side else avail.wave[avail.side==row.side])
        original = set(subset.wave[subset['early'+d]])
        captured = set(a.wave[a['early'+d]])
        assert captured<=original<=universe
        net,g,known = a['net'+d],a['gross'+d],a.complete
        right = g>0
        bad = known&(200*a.side*(a.exit-a['entry'+d])<=-a['entry'+d])
        sustained = right&(a['mid30'+d]>0)&(a['mid45'+d]>0)
        eq([len(a),len(subset)-len(a),right.sum(),right.mean(),g.count(),g.isna().sum(),bad.sum(),
            bad[known].mean(),(g<0).sum(),(g*a.side*a.previous>0).sum(),sum(known&~a['untouched'+d]),
            sum(right&a['clear'+d]),sum(sustained),len(captured),len(universe),len(universe-captured),
            len(original-captured),len(captured)/len(original) if original else np.nan,
            sum(sustained&a['early'+d]&(g>14)),sum(net>0),g.mean(),a['funding'+d].mean(),net.mean(),
            a['stress'+d].mean()],
           [row.sent,row.withheld,row.right,row.accuracy,row.priced,row.unknown,row.large,row.large_rate,
            row.toward,row.previous,row.touched,row.clear_right,row.held,row.caught,row.available,row.missed,
            row.lost,row.retained,row.joint,row.positive,row.gross,row.fund,row.net,row.stress])
        if row.rule=='base' and row.delay==89:
            baseline = away[away.side==row.side].iloc[0]
            eq([row.sent,row.priced,row.right,row.accuracy,row.gross,row.positive,row.net,row.stress],
               [baseline.n,baseline.priced,baseline.correct,baseline.accuracy,baseline.gross,baseline.positive,
                baseline.net,baseline.stress])
    for row in cancel.itertuples():
        a = f[f.guard]
        if row.side:
            a = a[a.side==row.side]
        lost = a[a.first_minute!='clear']
        eq([len(a),len(lost),sum(lost.first_minute=='hit'),sum(lost.first_minute=='bad'),
            lost.correct89.sum(),lost.large89.sum(),sum(lost.net89>0),sum(lost.joint89),
            sum(a.receipt&a.complete&~a.untouched89)],
           [row.guard,row.cancelled,row.touched,row.bad,row.right,row.large,row.net_positive,
            row.joint,row.remaining_touched])


def matching(f,match):
    bins = pd.DataFrame(dict(y=f.year,block=(f.day-275)//90,side=f.side))
    for scheme,names in [('all_five',RULES[:5]),('two',['base','guard'])]:
        counts = f[names].groupby([bins.y,bins.block,bins.side]).transform('sum')
        minimum = counts.min(axis=1)
        for r in match[match.scheme==scheme].itertuples():
            use = f[r.rule] if not r.side else f[r.rule]&(f.side==r.side)
            weight = minimum[use]/counts.loc[use,r.rule]
            known = weight[f.loc[use,'complete']].sum()
            hits = weight[f.loc[use,'correct89']].sum()
            errors = weight[f.loc[use,'large89']].sum()
            amount = weight.sum()
            net = weight.dot(f.net89[use].fillna(0))
            eq([use.sum(),amount,use.sum()-amount,len(bins[use&(minimum>0)].drop_duplicates()),known,hits,
                errors,hits/amount if amount else np.nan,errors/known if known else np.nan,
                net/known if known else np.nan],
               [r.n,r.kept,r.dropped,r.strata,r.expected_known,r.expected_right,r.expected_large,
                r.accuracy,r.large_rate,r.net])


def bootstrap(f,cal,pairs):
    start = int(cal.begin.min())
    n = len(range(start,int(cal.end.max()),604800000))
    def ci(z):
        return np.nanquantile(z,[.025,.975])
    for row in pairs.itertuples():
        q = f if not row.side else f[f.side==row.side]
        for rule in ['guard','base','direction','quiet']:
            a = q[q[rule]]
            block = (a.t-1-start)//604800000
            mat = a.groupby(block).agg(right=('correct89','sum'),n=('j','size'),
                      error=('large89','sum'),known=('complete','sum')).reindex(range(n),fill_value=0)
            rng = np.random.default_rng(2317)
            arr = mat.values
            draws = np.vstack([arr[rng.integers(n,size=(250,n))].sum(1) for _ in range(40)])
            with np.errstate(invalid='ignore'):
                rates = draws[:,::2]/draws[:,1::2]
            obs = arr.sum(0)[::2]/arr.sum(0)[1::2]
            if rule=='guard':
                primary,point = rates,obs
                eq([len(a),*obs,*ci(rates[:,0]),*ci(rates[:,1]),a.net89.mean(),a.joint89.sum()],
                   [row.n,row.accuracy,row.large_rate,row.lo,row.hi,row.err_lo,row.err_hi,row.net,row.joint])
            else:
                for i,label in enumerate(['acc','large']):
                    key = rule+'_'+label
                    delta = primary[:,i]-rates[:,i]
                    eq([point[i]-obs[i],*ci(delta),np.isfinite(delta).sum()],
                       [getattr(row,key+s) for s in ('','_low','_high','_n')])
        assert row.passed==(row.n>=40 and row.accuracy>=.70 and row.lo>.60 and row.joint>0 and row.net>0
                            and min(row.base_acc_low,row.direction_acc_low)>0
                            and max(row.base_large_high,row.direction_large_high)<0)


def tails(k,f):
    # Extra descriptive breakdown. "withheld" includes the silent rows of that rule.
    for side in [0,1,-1]:
        q = f if not side else f[f.side==side]
        for rule in RULES:
            for state in (['sent'] if rule=='base' else ['sent','withheld']):
                a = q[q[rule] if state=='sent' else ~q[rule]]
                signed = a.side*(a.exit-a.entry89)
                g = a.gross89
                extreme = g.idxmin() if g.count() else None
                yield dict(venue=k,side=side,rule=rule,state=state,n=len(a),known=g.count(),
                           gain50=sum(a.complete&(200*signed>=a.entry89)),loss50=int(a.large89.sum()),
                           avg_gain=g[g>0].mean(),avg_loss=g[g<0].mean(),net=a.net89.mean(),
                           worst=g.min(),worst_t=a.t.loc[extreme] if extreme is not None else None,
                           joint=int(a.joint89.sum()))


def run(file):
    pin('FORECAST','RESULTS')
    take = lambda name: read(HERE/'results'/name)
    ledger = take('ledger.csv.gz')
    wave = read(old.WAVE/'results/members.csv.gz')
    calendar = read(REV/'results/calendar.csv')
    previous = read(FIRST/'away.csv')
    reports = [take(tag+'.csv') for tag in ['summary','cancel','paired','matched']]
    tables = []
    for k in ['bn','okx']:
        for period in ['main','2024','2025','2026']:
            years = [2024,2025] if period=='main' else [int(period)]
            def group(frame):
                return frame[(frame.venue==k)&frame.year.isin(years)]
            f = group(ledger)
            s,c,p,m = [t[(t.venue==k)&(t.period==period)] for t in reports]
            away = previous[(previous.venue==k)&(previous.line=='prior')&
                            (previous.period==('late' if period=='main' else period))]
            summaries(f,group(wave),s,away,c)
            if period=='main':
                matching(f,m)
                bootstrap(f,group(calendar),p)
                tables.extend(tails(k,f))
    print('verified summary / cancelled / paired / matched',*[len(t) for t in reports])
    pd.DataFrame(tables).to_csv(file,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
