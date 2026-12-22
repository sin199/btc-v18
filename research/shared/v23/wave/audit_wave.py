"""Independent minute scan, fixed-width slicing and record-by-record verification."""
from bisect import bisect_right
from collections import defaultdict
from clocks_wave import (HERE, Path, sys, np, pd, GROUPS, D, STEP, MINUTE, H, START,
                         pinned, market, read)
from audit_timing import eq, scan

RULES = ('old', 'pace', 'gap')
STATES = 'impossible warmup no_raw blocked late repriced wrong hit'.split()


def labels(b, m, valid, x, w):
    idx = np.flatnonzero(valid[START:])+START
    _, start, touch, close, end = scan(m, idx, 0, 15)
    use = (touch == close) & (close != 0)
    j = idx[use]
    t = b.t.values[j]
    for name, expected in dict(j=j, t=t, side=touch[use], touch=t+start[use]*MINUTE,
          confirm=t+end[use]*STEP, ready=np.isfinite(x.values[j]).all(1),
          second15=scan(m, j, 1, 15)[0], second89=scan(m, j, 2, 89)[0]).items():
        np.testing.assert_array_equal(w[name], expected)


def partition(w, width):
    by_id = defaultdict(list)
    for sign in (-1, 1):
        part = w[w.side == sign].sort_values('touch')
        stamps, ids = part.touch.to_list(), part.j.to_list()
        left = 0
        while left < len(ids):
            stop = bisect_right(stamps, stamps[left]+width*MINUTE)
            by_id[sign*stamps[left]].extend(ids[left:stop])
            left = stop
    assert sum(map(len, by_id.values())) == len(w)
    return by_id


def inspect(w, calls, width):
    details = {r.j: r for r in w.itertuples()}
    raw = {r.j: r for r in calls.itertuples()}
    chosen = {p: {j for j, r in raw.items() if getattr(r, p) == 'sent'} for p in RULES}
    times = {p: sorted(raw[j].t for j in chosen[p]) for p in RULES}
    for wave, ids in partition(w, width).items():
        start = abs(wave)
        s = 1 if wave > 0 else -1
        cand = set(ids).intersection(raw)
        out = dict(wave=wave, onset=start, side=s, anchors=len(ids), raw=len(cand))
        for p in RULES:
            end = bisect_right(times[p], start)
            out[p+'_near'] = bool(end and times[p][end-1] >= start-60*MINUTE)
            out[p+'_issued'] = len(cand & chosen[p])
        for delay in [15, 89]:
            d = str(delay)
            early = {j for j in ids if details[j].t+delay*1000 <= start-10*MINUTE}
            valid = {j for j in early if getattr(details[j], 'second'+d) == s}
            ready = {j for j in valid if details[j].ready}
            out['possible'+d] = bool(valid)
            out['usable'+d] = bool(ready)
            out['raw_ok'+d] = bool(ready & cand)
            if width == 30:
                for j in ids:
                    assert details[j].wave == wave and getattr(details[j], 'valid'+d) == (j in valid)
            for p in RULES:
                sent = cand & chosen[p]
                timely = sent & ready
                right = [j for j in timely if raw[j].dual == s]
                conditions = [valid, ready, cand, sent, early & sent, timely, right]
                out[p+d] = next((a for a, item in zip(STATES, conditions) if not item), 'hit')
                if delay == 15:
                    out[p+'_lead'] = (start-raw[min(right)].t)/MINUTE-.25 if right else np.nan
                    out[p+'_post'] = bool(sent and min(raw[j].t for j in sent) >= start)
                if p == 'old':
                    for key in ('a1', 'hour'):
                        out[key+d] = any(getattr(raw[j], key) == s for j in timely)
                    out['long'+d] = bool(timely and s == 1)
                    out['short'+d] = bool(timely and s == -1)
        yield out


def coverage(g, table):
    assert len(table) == 18
    for r in table.itertuples():
        a = g[g.side == r.side] if r.side else g
        d, p = str(r.delay), r.rule
        names = a[p+d]
        counts = names.value_counts()
        for key in STATES:
            assert counts.get(key, 0) == getattr(r, key)
        assert len(a) == r.waves and sum(a['possible'+d]) == r.possible
        assert sum(a['usable'+d]) == r.usable and r.missed == r.usable-r.hit
        assert sum(a['raw_ok'+d]) == r.raw_usable
        assert sum(a[p+'_near'] & (names == 'no_raw')) == r.no_raw_other == r.no_raw-r.no_raw_quiet
        for state in ('blocked', 'late'):
            assert sum((names == state) & a['raw_ok'+d]) == getattr(r, state+'_usable')
        if r.delay == 15:
            assert sum((names == 'late') & a[p+'_post']) == r.post


def paired(g, b, r):
    old = set(g.wave[g.old15 == 'hit'])
    new = set(g.wave[g.pace15 == 'hit'])
    assert len(new-old) == r.gained and len(old-new) == r.lost
    assert len(g) == r.waves and len(new) == r.pace and len(old) == r.old
    assert sum(g.usable15) == r.usable
    assert sum(i > 0 for i in new)-sum(i > 0 for i in old) == r.up_change
    assert len(new)-len(old)-r.up_change == r.down_change
    assert sum(g.pace89 == 'hit')-sum(g.old89 == 'hit') == r.change89
    n = (len(b)//D-275+6)//7
    start = int(b.t.iloc[START])-STEP
    weekly = np.zeros((n, 2), dtype=np.int64)
    for i in g.wave[g.usable15]:
        week = (abs(i)-start)//(7*D*STEP)
        weekly[week] += [1, int(i in new)-int(i in old)]
    weights = np.zeros((10000, n), dtype=np.int64)
    for col in np.random.default_rng(2309).integers(0, n, size=weights.shape).T:
        weights[np.arange(len(weights)), col] += 1
    total, diff = (weights@weekly).T
    keep = total > 0
    assert sum(~keep) == r.discarded
    pct = .625 if r.venue == 'okx' and r.year < 2026 else 2.5
    eq(np.percentile(diff[keep]/total[keep], [pct, 100-pct]), [r.low, r.high])
    eq([1-pct/50, (len(new)-len(old))/r.usable], [r.level, r.delta])


def score(f, w, legs, summary, g, matched):
    lookup = {r.j: r for r in w.itertuples()}
    for r in f.itertuples():
        m = lookup.get(r.j)
        if m is None:
            assert r.y15 == r.y89 == r.point == r.wave == 0
        else:
            assert r.wave == m.wave
            assert r.point == m.side*int(m.touch-m.t >= 11*MINUTE and m.second15 == m.side)
            assert r.y15 == m.side*int(m.valid15) and r.y89 == m.side*int(m.valid89)
    alt = {'long': 1, 'short': -1}
    ledger = {(r.j, r.side): r for r in legs.itertuples()}
    assert len(summary) == 21
    for r in summary.itertuples():
        rule = r.rule
        p = rule if rule in RULES else 'old'
        records, costs, correct, later, leads = [], [], [], [], []
        for a in f.itertuples():
            if getattr(a, p) != 'sent':
                continue
            s = alt[rule] if rule in alt else getattr(a, 'dual' if rule in RULES else rule)
            if r.side and r.side != s:
                continue
            leg = ledger[a.j, s]
            hit = a.y15 == s
            if hit:
                correct.append(a.wave)
                leads.append((abs(a.wave)-a.t-15000)/MINUTE)
            if a.y89 == s:
                later.append(a.wave)
            if leg.fill:
                costs.append((leg.funded, leg.stress_funded))
            records.append((a.complete, a.j%D < 96, a.j%D >= 192, a.point == s, bool(a.y15), hit and leg.target))
        n = len(records)
        eq(np.sum(np.array(records).reshape(-1, 6), axis=0),
           [r.complete, r.early_hours, r.late_hours, r.point_hit, r.eligible, r.joint])
        eq([n, len(correct), len(set(correct)), len(later), len(set(later)), 0, len(costs)],
           [r.sent, r.hit, r.waves, r.hit89, r.waves89, r.hit90, r.fills])
        eq([r.hit/n if n else np.nan, r.hit/r.eligible if r.eligible else np.nan,
            np.median(leads) if leads else np.nan], [r.rate, r.conditional, r.lead])
        eq(np.mean(costs, axis=0) if costs else [np.nan]*2, [r.funded, r.stress])
        eq(sum(z[0] for z in costs)/n if n else np.nan, r.per_alert)
    ref = matched.set_index('metric').actual.to_dict()
    assert ref == dict(covered=sum(g.old15.isin(['hit','wrong'])), up=sum(g.long15),
                       down=sum(g.short15), hit15=sum(g.old15 == 'hit'), hit89=sum(g.old89 == 'hit'))


def run(out):
    pinned('CALLS', 'RESULTS', 'MATCHED')
    src = {p.stem.split('.')[0]: read(p) for p in (HERE/'results').glob('*.csv*')}
    src.update(calls=read(HERE/'calls.csv.gz'), matched=read(HERE/'matched/summary.csv'))
    rows = []
    for k, y in GROUPS:
        b, m, valid, x = market(k, y)
        def data(name):
            a = src[name]
            return a[(a.venue == k) & (a.year == y)].reset_index(drop=True)
        w = data('members')
        labels(b, m, valid, x, w)
        c = data('coverage')
        for width in [15, 60, 30]:
            g = pd.DataFrame(inspect(w, data('calls'), width))
            coverage(g, c[c.width == width])
            rows.append(dict(venue=k, year=y, width=width, windows=len(w), waves=len(g),
                        usable15=sum(g.usable15), usable89=sum(g.usable89)))
        actual = data('waves').drop(columns=['venue', 'year']).set_index('wave').sort_index()
        pd.testing.assert_frame_equal(actual, g.set_index('wave').sort_index()[actual.columns], check_exact=True)
        paired(g, b, data('paired').iloc[0])
        score(data('issues'), w, data('legs'), data('summary'), g, data('matched'))
        print(k, y, 'labels, membership, reasons, resampling and totals OK', flush=True)
    pd.DataFrame(rows).to_csv(out, index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
