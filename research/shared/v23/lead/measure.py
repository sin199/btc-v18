"""Join pre-issued decisions to the frozen wave universe. No parameter fitting."""
from forecast import (HERE, WAVE, np, pd, MINUTE, GROUPS, STEP, D, START,
                      sys, Path, pin, market, read, GZIP)
from score import legs_for

RULES = dict(old=('old', 'dual'), lead=('lead', 'signal'), free=('free', 'signal'),
             retime=('lead', 'dual'), redirect=('old', 'signal'),
             hour=('lead', 'hour'), long=('lead', 1), short=('lead', -1))


def attach(raw, members, valid):
    q = raw[raw.old | raw.lead.eq('sent') | raw.free.eq('sent')].copy()
    q['complete'] = valid[q.j]
    a = members.set_index('j').reindex(q.j)
    q['wave'] = a.wave.fillna(0).values.astype(np.int64)
    for d in (15, 89):
        q['y'+str(d)] = np.where(a[f'valid{d}'].eq(True), a.side, 0).astype(int)
    assert not ((~q.complete) & q.wave.ne(0)).any()
    return q


def stats(q, legs, rule):
    clock, vote = RULES[rule]
    chosen = q.old if clock == 'old' else q[clock].eq('sent')
    f = q[chosen].copy()
    f['side'] = f[vote] if isinstance(vote, str) else vote
    a = f.merge(legs, on=['venue', 'year', 't', 'j', 'side'], how='left', validate='1:1')
    assert a.complete.equals(a.status.notna())
    for s in (0, 1, -1):
        h = a if s == 0 else a[a.side == s]
        hit = h.y15.eq(h.side)
        yes = h.y15.ne(0)
        stress = h.y89.eq(h.side)
        yield dict(rule=rule, side=s, sent=len(h), complete=sum(h.complete), eligible=sum(yes),
                   hit=sum(hit), conditional=hit[yes].mean(), rate=hit.mean(),
                   waves=h.wave[hit].nunique(), hit89=sum(stress), waves89=h.wave[stress].nunique(),
                   hit90=0, fills=sum(h['fill'].eq(True)), joint=sum(hit & h.target.eq(True)),
                   funded=h.funded.mean(), stress=h.stress_funded.mean(),
                   per_alert=h.funded.fillna(0).mean() if h.complete.all() else np.nan)


def trace(waves, members, raw):
    cols = ['venue', 'year', 'wave', 'onset', 'side', 'usable15', 'usable89', 'old15', 'old89']
    w = waves[cols].copy()
    w['absent'] = waves.raw.eq(0)
    f = members.merge(raw, on=['j', 't', 'venue', 'year'], validate='1:1')
    for d in (15, 89):
        valid = f[f[f'valid{d}']]
        w[f'candidate{d}'] = w.wave.isin(valid.wave[valid.raw])
        for name in ('old', 'lead', 'free', 'retime', 'redirect'):
            clock, voice = RULES[name]
            sent = valid[valid.old] if clock == 'old' else valid[valid[clock] == 'sent']
            first = sent[sent.side.eq(sent[voice])].groupby('wave').t.min()
            if name == 'old':
                np.testing.assert_array_equal(w[f'old{d}'].eq('hit'), w.wave.isin(first.index))
            else:
                w[f'{name}{d}'] = w.wave.isin(first.index)
            if name == 'lead':
                w[f'aligned{d}'] = w.wave.isin(sent.wave)
            if d == 15 and name in ('old', 'lead'):
                w[name+'_ms'] = w.wave.map(first).fillna(0).astype(np.int64)
    times = raw.loc[raw.lead.eq('sent'), 't'].values
    w['near'] = (np.searchsorted(times, w.onset, 'right') > np.searchsorted(times, w.onset-60*MINUTE))
    w['same_window'] = w.wave.isin(f.wave[f.lead == 'sent'])
    return w


def coverage(w):
    for d in (15, 89):
        for s in (0, 1, -1):
            p = w[w[f'usable{d}'] & (w.side.eq(s) if s else True)]
            yes = p[f'lead{d}']
            baseline = p[f'old{d}'].eq('hit')
            cand = p[f'candidate{d}']
            aligned = p[f'aligned{d}']
            assert (yes <= aligned).all() and (aligned <= cand).all()
            yield dict(side=s, delay=d, usable=len(p), old=sum(baseline), lead=sum(yes),
                       gained=sum(yes & ~baseline), lost=sum(~yes & baseline), missed=sum(~yes),
                       no_eligible_candidate=sum(~cand), blocked=sum(cand & ~aligned),
                       wrong=sum(aligned & ~yes), original_absent=sum(p.absent),
                       recovered_absent=sum(p.absent & yes), nearby_unmatched=sum(p.near & ~p.same_window),
                       free=sum(p[f'free{d}']), retime=sum(p[f'retime{d}']), redirect=sum(p[f'redirect{d}']))


def paired(w, k, y, first):
    n = 13 if y == 2026 else 52
    rows = np.zeros((n, 2), dtype=int)
    blocks = (w.onset-first)//(7*D*STEP)
    assert blocks.between(0, n-1).all()
    diff = w.lead15.astype(int)-w.old15.eq('hit').astype(int)
    np.add.at(rows, blocks, np.column_stack([w.usable15, diff]).astype(int))
    ix = np.random.default_rng(2310).integers(n, size=(10000, n))
    total, delta = rows[ix].sum(axis=1).T
    valid = total > 0
    tail = .00625 if k == 'okx' and y < 2026 else .025
    lo, hi = np.quantile(delta[valid]/total[valid], [tail, 1-tail])
    common = w[w.lead15 & w.old15.eq('hit')]
    mins = (common.old_ms-common.lead_ms)/MINUTE
    return dict(usable=sum(w.usable15), old=sum(w.old15 == 'hit'), lead=sum(w.lead15),
                change=sum(diff), delta=sum(diff)/sum(w.usable15), low=lo, high=hi,
                level=1-2*tail, discarded=sum(~valid), common=len(common),
                earlier=sum(mins > 0), same=sum(mins == 0), later=sum(mins < 0),
                median_extra=mins.median())


def run(out):
    pin('FORECASTS')
    files = [HERE/'predictions/calls.csv.gz', WAVE/'results/members.csv.gz', WAVE/'results/waves.csv.gz']
    tables = [read(p) for p in files]
    stages = {k: [] for k in ['waves', 'issues', 'legs']}
    cover, summary, tests = [], [], []
    for k, y in GROUPS:
        b, _, valid, _ = market(k, y)
        raw, members, waves = [g[(g.venue == k) & (g.year == y)] for g in tables]
        q = attach(raw, members, valid)
        w = trace(waves, members, raw)
        legs = legs_for(k, y, b, q[q.complete])
        meta = dict(venue=k, year=y)
        for rule in RULES:
            for row in stats(q, legs, rule):
                if not row['side'] and rule in ['old', 'lead', 'retime', 'redirect', 'free']:
                    for d in (15, 89):
                        key = rule+str(d)
                        wave_hits = sum(w[key] == 'hit') if rule == 'old' else sum(w[key])
                        assert wave_hits == row['waves' if d == 15 else 'waves89']
                summary.append(dict(**meta, **row))
        cover.extend(dict(**meta, **r) for r in coverage(w))
        tests.append(dict(**meta, **paired(w, k, y, b.t.iat[START]-STEP)))
        for key, part in [('waves', w), ('issues', q), ('legs', legs)]:
            stages[key].append(part)
        print(k, y, tests[-1]['old'], tests[-1]['lead'], 'incomplete', sum(~q.complete), flush=True)
    out.mkdir(exist_ok=False, parents=True)
    for name, items in stages.items():
        pd.concat(items, ignore_index=True).to_csv(out/f'{name}.csv.gz', index=False, compression=GZIP)
    for name, items in [('coverage', cover), ('summary', summary), ('paired', tests)]:
        pd.DataFrame(items).to_csv(out/f'{name}.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
