"""Verify quotes by timestamp, funding cashflows, walk-forward decisions and summaries."""
from collections import defaultdict
from replay import (HERE, LEAD, WAVE, KEY, Path, sys, GROUPS, D, H, STEP, MINUTE, START,
                    DAY, SLOT, LAGS, np, pd, read, market, pin)
from audit_clock import charges
from audit_timing import eq
from audit_grade import rates


def raw_quote(venue,year,base,fixed,acted,published):
    b,m,v,_ = market(venue,year)
    prices = {int(r.t):r.close for r in b.itertuples()}
    if year >= 2024:
        marks = rates(venue,b)
    else:
        raw = read(HERE.parent/'timing/data/funding.csv')
        odd = raw[(abs(raw.stamp-raw.time_ms)>1000) & raw.venue.eq(venue)]
        for row in odd.itertuples():
            assert not base.t.between(min(row.stamp,row.time_ms)-H*STEP,max(row.stamp,row.time_ms)).any()
        rows = raw[(raw.venue==venue) & (abs(raw.stamp-raw.time_ms)<=1000)]
        marks = {int(r.stamp):r.rate*prices[r.stamp] for r in rows.itertuples() if r.stamp in prices}
    records = {}
    start = int(b.t.iat[0])-STEP
    for row in base.itertuples():
        assert row.t == start+(row.j+1)*STEP
        assert v[row.j]
        p0 = prices[row.t]
        due = row.t+H*STEP
        p1 = prices[due]
        record = dict(t=row.t, j=row.j, dual=row.dual, end=due)
        expected = published.loc[row.j] if row.j in published.index else None
        if expected is not None:
            eq(np.array([p0,p1])*10000,[expected.ref,expected.end])
        for lag in LAGS:
            quote_ms = row.t+lag*MINUTE
            entry = int(m[(quote_ms-start)//MINUTE,0])/10000.
            funded = sum(marks[stamp] for stamp in range(due-due%SLOT,quote_ms,-SLOT))
            ratio = p1/entry
            raw_bp = (ratio-1)*10000
            fee = 7*(1+ratio)
            funding_bp = funded/entry*10000
            net = (raw_bp-funding_bp)*row.dual-fee
            slip = (entry/p0-1)*10000*row.dual
            group = 'near' if abs(slip)<=5+1e-9 else ('chase' if slip>0 else 'adverse')
            record[lag] = (group,net)
            if expected is None:
                continue
            assert group == expected[f'bucket{lag}']
            eq([entry*10000,raw_bp,fee,funding_bp,net,slip,15*(1+ratio)],
               [expected[f'{key}{lag}'] for key in ('open','gross','fee','fund','net','drift','cost')])
        records[row.j] = record
    test = base[base.j>=START+60*D]
    eq(test.j,acted.j)
    for action in acted.itertuples():
        for lag in (1,2):
            history = [x for x in records.values() if action.t-60*DAY <= x['t']
                       and x['end'] < action.t and x['dual']==action.dual]
            group = records[action.j][lag][0]
            pool = [x[lag][1] for x in history]
            use = [x[lag][1] for x in history if x[lag][0]==group]
            mean = (sum(use)+20*np.mean(pool))/(len(use)+20) if pool else np.nan
            assert getattr(action,f'bucket{lag}') == group
            assert getattr(action,f'cap{lag}') == (group!='chase')
            assert getattr(action,f'learn{lag}') == (len(use)>=15 and mean>0)
            eq([len(pool),len(use),mean],
               [getattr(action,f'history{lag}'),getattr(action,f'group{lag}'),getattr(action,f'expected{lag}')])
    charges(b,venue,year,base,fixed)
    return int(sum(v[base.j])),len(acted)


def count(q, row):
    d = 1 if row.delay==15 else 2
    k = 5 if row.rule=='wait5' else d
    month = []
    n = 0
    waves = set()
    for r in q.itertuples():
        side = -1 if row.rule=='short' else (r.hour if row.rule=='hour' else r.dual)
        if row.side and row.side != side:
            continue
        n += 1
        if row.rule in ('cap','learn') and not getattr(r,f'{row.rule}{d}'):
            continue
        gross = side*getattr(r,f'gross{k}')
        raw = gross-side*getattr(r,f'fund{k}')
        j = k+1 if k!=5 else k
        late_gross = side*getattr(r,f'gross{j}')
        month.append([gross>0,late_gross>0,gross,raw-getattr(r,f'fee{k}'),raw-getattr(r,f'cost{k}'),
                      late_gross-side*getattr(r,f'fund{j}')-getattr(r,f'fee{j}')])
        if row.rule!='wait5' and getattr(r,f'y{row.delay}')==side:
            waves.add(r.wave_id)
    z = np.asarray(month).reshape(-1,6)
    m = z.mean(axis=0) if len(z) else [np.nan]*6
    eq([n,len(z),len(z)/n if n else np.nan,sum(z[:,0]),sum(z[:,3])/n if n else np.nan,
         len(waves) if row.rule!='wait5' else np.nan],
       [row.n,row.acted,row.kept,row.right,row.per_alert,row.waves])
    eq(m,[row.acc,row.extra_acc,row.gross,row.net,row.stress,row.extra_net])


def compare(q,r):
    lag = 1 if r.delay==15 else 2
    cells = defaultdict(list)
    years = {int(y):np.zeros((13 if y==2026 else 52,6)) for y in q.year.unique()}
    for row in q.itertuples():
        kept = getattr(row,f'cap{lag}')
        score = getattr(row,f'net{lag}')
        hit = row.dual*getattr(row,f'gross{lag}')>0
        cells[row.year,row.week,row.dual].append((kept,score,hit))
    for (year,w,_),data in cells.items():
        n,v,right = np.asarray(data).T
        count = n.sum()
        selected = n@v
        years[year][w] += (len(n),selected-v.sum(),count,selected-count*v.mean(),
                           n@right-count*right.mean(),selected)
    n,change,kept,excess,diff,net = sum(a.sum(0) for a in years.values())
    eq([n,kept,change/n,net/kept,excess/kept,diff],
       [r.alerts,r.acted,r.delta,r.net,r.vs_random_net,r.vs_random_right])
    rng = np.random.default_rng(2313)
    mass = np.zeros((10000,6))
    for y in sorted(years):
        a = years[y][60//7:]
        copies = np.zeros((10000,len(a)),int)
        for col in rng.integers(len(a),size=copies.shape).T:
            copies[np.arange(len(copies)),col] += 1
        mass += copies@a
    valid = mass[:,0]>0
    assert sum(~valid)==r.discarded
    eq(np.percentile(mass[valid,1]/mass[valid,0],[2.5,97.5]),[r.low,r.high])
    use = mass[:,2]>0
    eq(np.percentile(mass[use,3]/mass[use,2],[2.5,97.5]),[r.random_low,r.random_high])


def main(out):
    pin('ACTIONS','RESULTS')
    src = read(HERE.parent/'labels-test/results/issues.csv.gz')
    fixed = read(LEAD/'results/legs.csv.gz').merge(src[KEY],on=KEY,validate='m:1')
    actions = read(HERE/'actions.csv.gz')
    q = read(HERE/'results/ledger.csv.gz')
    members = read(WAVE/'results/members.csv.gz')
    rows = []
    for venue,year in GROUPS:
        def pick(f):
            return f[(f.venue==venue) & (f.year==year)]
        old,decisions,ledger = pick(src),pick(actions),pick(q)
        audited,heldout = raw_quote(venue,year,old,pick(fixed),decisions,ledger.set_index('j'))
        assert len(ledger)==len(decisions)
        pd.testing.assert_frame_equal(decisions.reset_index(drop=True),ledger[decisions.columns].reset_index(drop=True))
        pd.testing.assert_frame_equal(ledger[KEY+['wave_id','y15','y89']].reset_index(drop=True),
                                      old[old.j>=START+60*D][KEY+['wave_id','y15','y89']].reset_index(drop=True))
        rows.append(dict(venue=venue,year=year,alerts=audited,heldout=heldout,legs=2*audited))
        print(venue,year,'UTC quotes, matured data and costs verified',flush=True)
    summary = read(HERE/'results/summary.csv')
    cover = read(HERE/'results/coverage.csv')
    paired = read(HERE/'results/paired.csv')
    for venue,year in summary[['venue','year']].drop_duplicates().itertuples(index=False,name=None):
        def scope(f):
            return f[(f.venue==venue) & (f.year.eq(year) if year else f.year.lt(2026))]
        h = scope(q)
        def result_rows(table):
            return table[(table.venue==venue) & (table.year==year)]
        for row in result_rows(summary).itertuples():
            count(h,row)
        for row in result_rows(paired).itertuples():
            compare(h,row)
        w = scope(members)
        for row in result_rows(cover).itertuples():
            filt = w.ready & w.j.ge(START+60*D) & w[f'valid{row.delay}']
            gold = set(w.wave[filt & (w.side.eq(row.side) if row.side else True)])
            lag = 1 if row.delay==15 else 2
            old,keep = set(),set()
            for z in h.itertuples():
                if z.wave_id in gold and getattr(z,f'y{row.delay}')==z.dual:
                    old.add(z.wave_id)
                    if row.rule=='all' or getattr(z,f'{row.rule}{lag}'):
                        keep.add(z.wave_id)
            eq([len(gold),len(old),len(keep),len(old-keep),len(gold-keep)],
               [row.waves,row.original,row.captured,row.lost,row.missed])
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
