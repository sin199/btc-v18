"""Count from issued rows, reweight individual candidates and directly resample whole weeks."""
from verify_flow import prior, HERE, REV, pd, np, read, eq, verify, Path, sys

RULES = ['hour','price','raw','response','stale']
WEEK = 604800000


def check_summary(f,w,summary):
    for delay in ['15','89']:
        valid = w[w.ready & w['valid'+delay]]
        for row in summary[summary.delay==int(delay)].itertuples():
            q = f if row.side==0 else f[f.side==row.side]
            eligible = valid if not row.side else valid[valid.side==row.side]
            a = q[q[row.rule]=='sent']
            raw = q[q.raw=='sent']
            covered = set(a.wave[a['early'+delay]])
            baseline = set(raw.wave[raw['early'+delay]])
            available = set(eligible.wave)
            assert covered<=available
            gross,net,stress,fund = [a[c+delay] for c in ('gross','net','stress','funding')]
            good = gross>0
            held = good&(a['mid30'+delay]>0)&(a['mid45'+delay]>0)
            joint = held&(gross>14)&a['early'+delay]
            eq([len(a),gross.count(),good.sum(),good.mean(),sum(net>0),sum(good&(net<=0)),
                held.sum(),joint.sum(),len(covered),len(available),len(available-covered),
                len(baseline-covered),len(covered-baseline),gross.mean(),fund.mean(),net.mean(),stress.mean()],
               [row.sent,row.known,row.right,row.accuracy,row.paid,row.right_unpaid,row.held,row.joint,
                row.caught,row.available,row.missed,row.lost_raw,row.new_raw,row.gross,row.fund,row.net,row.stress])


def check_match(issued,pool,table):
    for scheme,names in [('market',['response','raw']),('quota',RULES),('mechanism',['stall','other'])]:
        if scheme=='mechanism':
            frame = pool
            active = pd.DataFrame(dict(stall=frame.stall,other=~frame.stall))
        else:
            frame = issued
            active = frame[names].eq('sent')
        keys = ['year','day','side']+([] if scheme=='quota' else ['size45','wide15'])
        size = active.groupby([frame[k] for k in keys]).transform('sum')
        keep = size.min(axis=1)
        for row in table[table.scheme==scheme].itertuples():
            use = active[row.rule] & (True if not row.side else frame.side==row.side)
            weights = keep[use]/size.loc[use,row.rule]
            wanted = np.dot(weights,frame.correct89[use])
            strata = len(frame.loc[use&(keep>0),keys].drop_duplicates())
            eq([use.sum(),weights.sum(),use.sum()-weights.sum(),strata,wanted,
                wanted/weights.sum() if weights.sum()>0 else np.nan],
               [row.count,row.budget,row.dropped,row.strata,row.expected,row.accuracy])


def check_intervals(f,calendar,table):
    start = int(calendar.begin.min())
    n = len(range(start,int(calendar.end.max()),WEEK))
    def bounds(scores):
        clean = scores[np.isfinite(scores)]
        return np.quantile(clean,[.025,.975]) if len(clean) else [np.nan,np.nan]
    for row in table.itertuples():
        q = f if not row.side else f[f.side==row.side]
        totals = []
        for name in ['response','raw','price']:
            a = q[q[name]=='sent']
            if name=='response':
                eq([len(a),a.net89.mean(),sum(a.joint89)],[row.sent,row.net,row.joint])
            week = (a.t-start-1)//WEEK
            counts = a.correct89.groupby(week).agg(['sum','size']).reindex(range(n),fill_value=0)
            totals.append(counts.values)
        weekly = np.column_stack(totals)
        assert sum(weekly[:,1]>0)==row.weeks
        rng = np.random.default_rng(2323)
        draws = np.vstack([weekly[rng.integers(n,size=(250,n))].sum(1) for _ in range(40)])
        with np.errstate(invalid='ignore'):
            rates = draws[:,::2]/draws[:,1::2]
            levels = weekly.sum(0)[::2]/weekly.sum(0)[1::2]
        eq([*levels,*bounds(rates[:,0])],[row.accuracy,row.raw,row.price,row.low,row.high])
        for col,key in [(1,'raw'),(2,'price')]:
            delta = rates[:,0]-rates[:,col]
            eq([levels[0]-levels[col],*bounds(delta),sum(np.isfinite(delta))],
               [getattr(row,key+'_'+field) for field in ['delta','low','high','draws']])
        assert row.passed == (row.sent>=40 and row.accuracy>=.70 and row.low>.60
                              and min(row.raw_low,row.price_low)>0 and row.net>0 and row.joint>0)


def diagnostic(f,w,pool,venue,period):
    # Descriptive only. Each wave classified once; no new tradable filter.
    available = w[w.ready&w.valid89]
    possible = available.merge(pool[['year','t','side']],on=['year','t','side'],validate='1:1')
    same = f[f.response=='sent'].copy()
    same['both'] = same.duplicated(['t','side'],keep=False)
    selected = same[same.venue==venue]
    for s in [1,-1,0]:
        def sub(df):
            return df if s==0 else df[df.side==s]
        q = sub(selected)
        shared = q[q.both]
        offered = set(sub(available).wave)
        feasible = set(sub(possible).wave)
        got = set(q[q.early89].wave)
        assert got<=feasible<=offered
        yield dict(venue=venue,period=period,side=s,available=len(offered),candidate_waves=len(feasible),
                   excluded=len(offered-feasible),unselected=len(feasible-got),caught=len(got),
                   total=len(q),both=len(shared),both_right=int(shared.correct89.sum()),
                   both_net=shared.net89.mean(),both_joint=int(shared.joint89.sum()),
                   solo=len(q)-len(shared),solo_right=int(q.correct89.sum()-shared.correct89.sum()))


def run(outfile):
    verify('ACTIONS','RESULTS')
    get = lambda name: read(HERE/'results'/name)
    labels = pd.concat([read(REV/'results/early_windows.csv.gz'),read(prior.WAVE/'results/members.csv.gz')])
    alerts = get('ledger.csv.gz')
    calendar = read(REV/'results/calendar.csv')
    pool = read(HERE/'predictions/pool.csv.gz').merge(get('pool_grade.csv.gz'),on=['venue','t'],validate='1:1')
    summary,matched,paired = [get(s+'.csv') for s in ['summary','matched','paired']]
    out = []
    for (k,period),summary_part in summary.groupby(['venue','period']):
        years = {'main':[2022,2023,2024,2025],'early':[2020,2021]}.get(period)
        if years is None:
            years = [int(period)]
        def group(df):
            return df[(df.venue==k)&df.year.isin(years)]
        def table(df):
            return df[(df.venue==k)&(df.period==period)]
        f,w,p = group(alerts),group(labels),group(pool)
        check_summary(f,w,summary_part)
        if not table(paired).empty:
            check_match(f,p,table(matched))
            check_intervals(f,group(calendar),table(paired))
            if period!='early':
                out.extend(diagnostic(alerts[alerts.year.isin(years)],w,p,k,period))
    pd.DataFrame(out).to_csv(outfile,index=False)
    print('checked rows:',len(summary),len(matched),len(paired))


if __name__=='__main__':
    run(Path(sys.argv[1]))
