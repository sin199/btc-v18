"""Verify the follow-up calendar independently and re-tabulate both experiments."""
from audit_breadth import (Path,HERE,sys,json,raw_files,features,scores,market,GROUPS,WAVE,check,
                            np,pd,D,read,eq,prices,events,STEP,sliding_window_view)
from audit_timing import scan

WEEK = 604800000


def clock(a,b,x,k,y,raw,weights):
    hi,lo,cl = [np.rint(b[s].values*10000) for s in ['high','low','close']]
    amplitude = np.full(len(b),np.nan)
    amplitude[2:] = (sliding_window_view(hi,3).max(1)-sliding_window_view(lo,3).min(1))*10000/cl[2:]
    subset,full,delay = features(b,raw)
    good = (amplitude<25)&np.isfinite(x.values).all(1)
    shared = good & np.isfinite(full).all(1)
    np.testing.assert_array_equal(a.quiet,amplitude[a.j]<25)
    assert (b.t.values[a.j]==a.t).all()
    np.testing.assert_array_equal(a.hour,np.sign(cl[a.j]-cl[a.j-12]))
    for day in range(275,len(b)//D,30):
        z = json.loads((HERE/'predictions/models'/f'{k}-{y}-{day}.json').read_text())['models']
        c = np.arange((day-60)*D,day*D-12)
        cal = c[shared[c]]
        assert len(cal)>0
        part = a[a.day==day]
        for name,feature in [('btc',subset),('breadth',full),('stale',delay)]:
            model = 'breadth' if name=='stale' else name
            fit = z[model]
            rank = np.sort(scores(full if name=='stale' else feature,cal,fit))
            upper = np.interp(.9995*(len(rank)-1),np.arange(len(rank)),rank)
            lower = np.interp(.0005*(len(rank)-1),np.arange(len(rank)),rank)
            r = weights.query('model==@model and day==@day').iloc[0]
            eq([upper,-lower,len(rank)],[r.up,r.down,r.n])
            j = np.arange(day*D,min((day+30)*D,len(b)-12))
            j = j[good[j]&np.isfinite(delay[j]).all(1)] if name=='stale' else j[shared[j]]
            pred = scores(feature,j,fit)
            vote = np.where((pred>0)&(pred>=upper),1,np.where((pred<0)&(pred<=lower),-1,0))
            rows = part[part[name+'_raw']!=0]
            eq(rows.j,j[vote!=0])
            eq(rows[name+'_raw'],vote[vote!=0])
            mask = part.j.isin(j)
            eq(part.loc[mask,name+'_score'],scores(feature,part.j[mask].to_numpy(),fit))
            assert part.loc[~mask,name+'_score'].isna().all()
    for name in ('btc','breadth','stale'):
        used,last = set(),-86400000
        for r in a.itertuples():
            date = (r.t-1)//86400000
            label='none'
            if getattr(r,name+'_raw'):
                if r.t-last<3600000:
                    label='cooldown'
                elif date in used:
                    label='daily'
                else:
                    used.add(date)
                    last=r.t
                    label='boundary' if y in (2024,2025) and r.j//288 in [364,454] and r.j%288>=276 else 'sent'
            assert getattr(r,name)==label
    return amplitude


def cover(q,mem,rules):
    for row in rules.itertuples():
        if row.rule=='old':
            chosen = q.old.ne(0)
            direction = q.old
        elif row.rule.startswith('same_'):
            chosen = q.breadth.eq('sent')
            direction = q.hour if row.rule=='same_hour' else np.sign(q.btc_score)
        else:
            chosen = q[row.rule].eq('sent')
            direction = q[row.rule+'_raw']
        if row.side:
            chosen &= direction.eq(row.side)
        s = direction[chosen]
        f = q[chosen]
        d = str(row.delay)
        g = s*f['gross'+d]
        net = g-s*f['fund'+d]
        actual = net-f['fee'+d]
        valid = mem.ready&mem['valid'+d]
        keys = set(mem.wave[valid&(mem.side.eq(row.side) if row.side else True)])
        hit = f['y'+d].eq(s)
        caught = set(f.wave_id[hit])
        old = set(q.wave_id[(q.old!=0)&q.old.eq(q['y'+d])])&keys
        eq([len(s),f.complete.sum(),(g>0).sum(),(g==0).sum(),(g>0).mean(),
            g.mean(),actual.mean(),(net-f['stress'+d]).mean(),(actual>0).sum(),
            sum(hit),len(caught),len(keys),len(keys-caught),len(old-caught),len(caught-old)],
           [row.sent,row.known,row.right,row.flat,row.accuracy,row.gross,row.net,row.stress,
            row.net_positive,row.early,row.waves,row.eligible,row.missed,row.lost,row.gained])


def interval(q,r,start,stop):
    f = q[(q.breadth=='sent')&((q.breadth_raw==r.side) if r.side else True)]
    n = len(range(start,stop,WEEK))
    by_week = np.zeros((n,5))
    for row in f.itertuples():
        side = row.breadth_raw
        score = int(side*row.gross89>0)
        btc = int(row.btc_score*row.gross89>0)
        net = side*(row.gross89-row.fund89)-row.fee89
        by_week[(row.t-1-start)//WEEK]+=[1,score,score-btc,net if row.complete else 0,row.complete]
    rng = np.random.default_rng(2320)
    batch = np.vstack([by_week[rng.integers(n,size=(500,n))].sum(1) for _ in range(20)])
    pos = batch[:,0]>0
    lo,hi = np.percentile(batch[pos,1:3]/batch[pos,:1],[2.5,97.5],axis=0)
    good = batch[:,4]>0
    left,right = np.percentile(batch[good,3]/batch[good,4],[2.5,97.5])
    total,ok,delta,profit,known = by_week.sum(0)
    eq([total,(by_week[:,0]>0).sum(),ok,ok/total,lo[0],hi[0],ok-delta,
        delta/total,lo[1],hi[1],profit/known,left,right,pos.sum()],
       [r.sent,r.weeks,r.right,r.accuracy,r.low,r.high,r.same_btc_right,
        r.delta,r.delta_low,r.delta_high,r.net,r.net_low,r.net_high,r.draws])
    assert r.passed==bool(total>=40 and ok>=.7*total and lo[0]>.6 and lo[1]>0 and profit>0)
    if hasattr(r,'early_pass'):
        assert r.early_pass==bool(r.passed and f.y89.eq(f.breadth_raw).any())


def verify(cache,out):
    check('ACTIONS','RESULTS','QUIET','QUIET_RESULTS')
    raw = raw_files(cache)
    quiet = read(HERE/'quiet/actions.csv.gz')
    cal = read(HERE/'quiet/cuts.csv')
    manifest = read(WAVE/'results/data.csv')
    mem = read(WAVE/'results/members.csv.gz')
    waves = read(WAVE/'results/waves.csv.gz')
    paths = read(HERE/'quiet_results/paths.csv.gz')
    tally = read(HERE/'quiet_results/attribution.csv')
    trials = {}
    for name,directory in [('full','results'),('quiet','quiet_results')]:
        trials[name] = [read(HERE/directory/path) for path in ['ledger.csv.gz','summary.csv','paired.csv']]
    audits = []
    for k,y in GROUPS:
        def pick(f):
            return f[(f.venue==k)&(f.year==y)].reset_index(drop=True)
        b,m,v,x = market(k,y)
        a = pick(quiet)
        span = clock(a,b,x,k,y,raw,pick(cal))
        led = pick(trials['quiet'][0])
        pd.testing.assert_frame_equal(a[(a.old!=0)|(a.breadth=='sent')|(a.btc=='sent')|
                                        (a.stale=='sent')].reset_index(drop=True),led[a.columns])
        prior = pick(trials['full'][0])
        pd.testing.assert_frame_equal(led.loc[led.old!=0,['t','old']].reset_index(drop=True),
                                      prior.loc[prior.old!=0,['t','old']].reset_index(drop=True))
        prices(k,y,b,m,v,led)
        events(led,pick(waves),pick(mem))
        path = pick(paths)
        for tag,f in [('full',prior),('quiet',led)]:
            z = f[f.breadth=='sent']
            p = path[path.variant==tag]
            j = z.j.values
            eq(p.t,z.t)
            eq(p.side,z.breadth_raw)
            eq(p.prior15_range,span[j])
            c = b.close.values
            eq(p.signed_hour,(c[j]-c[j-12])*10000/c[j-12]*z.breadth_raw)
            eq(p.right,z.breadth_raw*z.gross89>0)
            eq(p.early,z.breadth_raw==z.y89)
            eq(p.complete,z.complete)
            eq(p.touch_min[p.complete],scan(m,j[z.complete],0,89)[1])
        audits.append(dict(venue=k,year=y,quiet_checked=len(a),issued=len(led),
                           missing=int(sum(~led.complete)),paths=len(path),blocks=len(pick(cal))//2))
        print(k,y,'verified',flush=True)
    for row in tally.itertuples():
        f = paths[(paths.venue==row.venue)&(paths.variant==row.variant)]
        f = f[f.year<2026] if row.period=='main' else f[f.year==2026]
        if row.side:
            f = f[f.side==row.side]
        eq([len(f),f.prior15_range.median(),sum(f.prior15_range<25),sum(f.signed_hour<0),
            f.signed_hour.median(),sum(f.touch_min.between(0,11)),sum(f.touch_min<0),sum(f.early),
            sum(f.right),sum(f.right&f.early)],
           [row.n,row.range_med,row.quiet,row.reverse,row.hour_med,row.touch_fast,row.no_touch,
            row.early,row.right,row.both])
    for ledger,summary,pairs in trials.values():
        for (k,period),table in summary.groupby(['venue','period']):
            limits = manifest[manifest.venue==k]
            dates = [int(period)] if period.isnumeric() else list(range(2022,2026))
            limits = limits[limits.year.isin(dates)]
            start = 1689379200000 if period=='prior' else int(limits.start_ms.min())
            stop = int(limits.end_ms.max())
            def scope(f):
                return f[(f.venue==k)&f.year.isin(dates)&(f.t>start)]
            q = scope(ledger)
            cover(q,scope(mem),table)
            for record in pairs[(pairs.venue==k)&(pairs.period==period)].itertuples():
                interval(q,record,start,stop)
    pd.DataFrame(audits).to_csv(out,index=False)


if __name__=='__main__':
    verify(Path(sys.argv[1]),Path(sys.argv[2]))
