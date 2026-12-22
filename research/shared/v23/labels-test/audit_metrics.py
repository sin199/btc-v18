"""Rebuild the fixed-calendar outcomes and audit the paired comparison and fills."""
from collections import defaultdict
from fit_labels import HERE, LEAD, Path, sys, GROUPS, market, np, pd, pin, read
from forecast import WAVE, MINUTE
from audit_clock import charges
from audit_wave import labels, partition
from receipt import check_prices
from audit_timing import eq

KEY = ['venue','year','j','t']


def paired(groups, result):
    for r in result.itertuples():
        q = pd.concat(groups[r.venue]) if not r.year else next(q for q in groups[r.venue] if q.year.iat[0] == r.year)
        per_week = defaultdict(lambda: np.zeros((52,2),dtype=int))
        altered = good = bad = unresolved = 0
        sides = np.zeros((2,2),dtype=int)
        for a in q.itertuples():
            changed = getattr(a,r.model) != getattr(a,r.base)
            direction = int(np.sign(a.r15_60))
            won = int(getattr(a,r.model) == direction)
            prior = int(getattr(a,r.base) == direction)
            altered += int(changed)
            good += int(won > prior)
            bad += int(won < prior)
            unresolved += int(changed and not direction)
            if direction:
                sides[int(direction==-1)] += [int(won>prior),int(won<prior)]
            per_week[a.year][a.week] += [1,won-prior]
        eq([len(q),altered,good,bad,unresolved,(good-bad)/len(q)],
           [r.n,r.flips,r.gain,r.loss,r.unresolved,r.delta])
        eq(sides,[[r.up_gain,r.up_loss],[r.down_gain,r.down_loss]])
        if r.year:
            continue
        rng = np.random.default_rng(2312)
        reps = np.zeros((10000,2),dtype=int)
        for y in sorted(per_week):
            count = np.zeros((10000,52),dtype=int)
            for draw in rng.integers(52,size=(10000,52)).T:
                count[np.arange(len(draw)),draw] += 1
            reps += count@per_week[y]
        pct = 1.25 if r.base=='window' else 2.5
        eq(np.percentile(reps[:,1]/reps[:,0],[pct,100-pct]),[r.low,r.high])


def totals(q, legs, wave_sets, summary, coverage):
    costs = {(r.year,r.j,r.side):r for r in legs.itertuples()}
    hits = {}
    for r in summary.itertuples():
        picked = [a for a in q.itertuples() if r.side==0 or r.side==getattr(a,r.model)]
        fills = []
        for row in picked:
            leg = costs[row.year,row.j,getattr(row,r.model)]
            if leg.fill:
                fills.append(leg)
        eq([len(picked),len(fills),sum(z.target for z in fills)], [r.sent,r.fills,r.targets])
        eq([np.mean([z.funded for z in fills]) if fills else np.nan,
            np.mean([z.stress_funded for z in fills]) if fills else np.nan,
            sum(z.funded for z in fills)/len(picked) if picked else np.nan],
           [r.funded,r.stress,r.funded_per_alert])
        for d in (15,89):
            vote = lambda row: getattr(row,r.model)
            passed = [a for a in picked if getattr(a,f'y{d}') == vote(a)]
            eq([len(passed),len({(a.year,a.wave_id) for a in passed}),sum(bool(getattr(a,f'y{d}')) for a in picked)],
               [getattr(r,f'early{d}'),getattr(r,f'waves{d}'),getattr(r,f'eligible{d}')])
            if not r.side:
                first = {}
                for a in passed:
                    first.setdefault((a.year,a.wave_id),a.t)
                hits[r.model,d] = first
            for h in (30,45,60):
                delta = np.array([getattr(a,f'r{d}_{h}')*vote(a) for a in picked])
                n = sum(delta>0)
                eq([n,n/len(delta) if len(delta) else np.nan,np.mean(delta) if len(delta) else np.nan],
                   [getattr(r,f'right{d}_{h}'),getattr(r,f'rate{d}_{h}'),getattr(r,f'mean_bp{d}_{h}')])
        assert r.right90_60 == 0
        f = [(abs(a.wave_id)-a.t)/MINUTE-.25 for a in picked if a.y15==getattr(a,r.model)]
        eq(np.mean(f) if f else np.nan,r.mean_lead_min)
    for r in coverage.itertuples():
        d = r.delay
        allow = wave_sets[d] if not r.side else {key for key in wave_sets[d] if np.sign(key[1])==r.side}
        right = hits[r.model,d].keys() & allow
        prior = hits['dual',d].keys() & allow
        lag = [(hits['dual',d][i]-hits[r.model,d][i])/MINUTE for i in right & prior]
        assert len(allow) == r.usable and len(right) == r.hit and len(allow-right) == r.missed
        eq([len(right-prior),len(prior-right),sum(a>0 for a in lag),sum(a==0 for a in lag),sum(a<0 for a in lag),
            np.median(lag) if lag else np.nan],
           [r.gained,r.lost,r.earlier,r.same,r.later,r.median_extra])


def verify_wave_inputs(b,m,valid,x,q,w,events):
    labels(b,m,valid,x,w)
    partitioned = partition(w,30)
    reference = {r.j:r for r in w.itertuples()}
    assert len(partitioned) == len(events)
    for r in events.itertuples():
        part = [reference[j] for j in partitioned[r.wave]]
        for d in (15,89):
            sides = [a.ready for a in part if a.t+d*1000 <= r.onset-600000 and getattr(a,'second'+str(d)) == r.side]
            assert any(sides) == getattr(r,'usable'+str(d))
    for a in q.itertuples():
        f = reference.get(a.j)
        if f is None:
            assert a.wave_id==a.y15==a.y89==0
        else:
            assert a.wave_id in partitioned and a.j in partitioned[a.wave_id] and f.wave==a.wave_id
            for d in (15,89):
                timely = a.t+d*1000 <= abs(a.wave_id)-600000
                expected = f.side if timely and getattr(f,'second'+str(d)) == f.side else 0
                assert getattr(a,'y'+str(d)) == expected


def main(out):
    pin('PREDICTIONS','RESULTS')
    ts = {name:read(HERE/'results'/file) for name,file in (
          ('issues','issues.csv.gz'),('summary','summary.csv'),('coverage','coverage.csv'),('paired','paired.csv'))}
    ts['old'] = read(WAVE/'calls.csv.gz').query("old == 'sent'")
    ts['legs'] = read(LEAD/'results/legs.csv.gz').merge(ts['issues'][KEY],on=KEY,validate='m:1')
    ts['prior'] = read(LEAD/'receipt/directions.csv').query('clock == "old" and delay == 15 and horizon == 60 and side == 0')
    ts['events'] = read(WAVE/'results/waves.csv.gz')
    ts['members'] = read(WAVE/'results/members.csv.gz')
    replay = defaultdict(list)
    rows = []
    for venue,year in GROUPS:
        def get(name):
            frame = ts[name]
            return frame[(frame.venue == venue) & (frame.year == year)]
        b,m,valid,x = market(venue,year)
        q,ledger,events = map(get, ('issues','legs','events'))
        pd.testing.assert_frame_equal(q[KEY+['dual','hour']].reset_index(drop=True),
                                      get('old')[KEY+['dual','hour']].reset_index(drop=True))
        assert q.complete.all() and valid[q.j].all()
        verify_wave_inputs(b,m,valid,x,q,get('members'),events)
        check_prices(b,m,q)
        charges(b,venue,year,q,ledger)
        wave_sets = {d:set(zip(events.year[events[f'usable{d}']],events.wave[events[f'usable{d}']])) for d in (15,89)}
        totals(q,ledger,wave_sets,get('summary'),get('coverage'))
        prior = get('prior').set_index('model')
        synopsis = get('summary').query('side == 0').set_index('model')
        eq(synopsis.loc[['dual','wave'],'right15_60'],prior.loc[['dual','signal'],'right'])
        if year < 2026:
            replay[venue].append(q)
        rows.append(dict(venue=venue,year=year,alerts=len(q),wave_count=len(events),legs=len(ledger)))
        print(venue,year,'wave, UTC prices and costs verified',flush=True)
    for venue in replay:
        q = pd.concat(replay[venue])
        ledger = ts['legs'].query('venue == @venue and year < 2026')
        events = ts['events'].query('venue == @venue and year < 2026')
        wave_sets = {d:set(zip(events.year[events[f'usable{d}']],events.wave[events[f'usable{d}']])) for d in (15,89)}
        totals(q,ledger,wave_sets,ts['summary'].query('venue == @venue and year == 0'),
               ts['coverage'].query('venue == @venue and year == 0'))
    all_groups = {k:[ts['issues'].query('venue == @k and year == @y') for y in range(2022,2027)] for k in replay}
    paired(replay,ts['paired'].query('year == 0'))
    paired(all_groups,ts['paired'].query('year != 0'))
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
