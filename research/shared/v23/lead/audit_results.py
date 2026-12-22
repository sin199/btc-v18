"""Use minute-by-minute paths, independent set joins and block weights to audit scoring."""
from bisect import bisect_right
from collections import defaultdict
from forecast import (np, pd, GROUPS, MINUTE, D, STEP, START, HERE, WAVE,
                      Path, sys, pin, market, read)
from audit_clock import charges
from audit_wave import labels, partition
from audit_timing import eq


def audit_issues(q, legs, table, members):
    records = {r.j: r for r in members.itertuples()}
    book = {(r.j, r.side): r for r in legs.itertuples()}
    for r in q.itertuples():
        row = records.get(r.j)
        if row is None:
            assert r.wave == r.y15 == r.y89 == 0
        else:
            assert r.j == row.j and r.wave == row.wave
            assert r.y15 == int(row.valid15)*row.side and r.y89 == int(row.valid89)*row.side
    assert len(table) == 24
    for res in table.itertuples():
        name = res.rule
        costs, caught, delayed = [], [], []
        n = ok = eligible = joint = 0
        for r in q.itertuples():
            active = r.old if name in ('old','redirect') else (
                     r.free == 'sent' if name == 'free' else r.lead == 'sent')
            if not active:
                continue
            sign = {'old':r.dual, 'retime':r.dual, 'hour':r.hour, 'long':1, 'short':-1}.get(name, r.signal)
            if res.side and sign != res.side:
                continue
            n += 1
            if not r.complete:
                assert (r.j, sign) not in book
                continue
            ok += 1
            leg = book[r.j, sign]
            if leg.fill:
                costs.append([leg.funded, leg.stress_funded])
            eligible += int(bool(r.y15))
            if r.y15 == sign:
                caught.append(r.wave)
                joint += int(leg.target)
            if r.y89 == sign:
                delayed.append(r.wave)
        eq([n, ok, eligible, len(caught), len(set(caught)), len(delayed), len(set(delayed)), 0, len(costs), joint],
           [res.sent, res.complete, res.eligible, res.hit, res.waves, res.hit89, res.waves89,
            res.hit90, res.fills, res.joint])
        eq([len(caught)/n if n else np.nan, len(caught)/eligible if eligible else np.nan],
           [res.rate, res.conditional])
        eq(np.mean(costs, axis=0) if costs else [np.nan]*2, [res.funded, res.stress])
        eq(sum(p[0] for p in costs)/n if n and n == ok else np.nan, res.per_alert)


def validate_waves(raw, w, members, old, coverage):
    groups = partition(members, 30)
    assert len(groups) == len(w) == len(set(w.wave))
    by_id = {r.j:r for r in members.itertuples()}
    candidates = {r.j:r for r in raw.itertuples()}
    times = sorted(r.t for r in candidates.values() if r.lead == 'sent')
    base = set(old.j)
    for r in w.itertuples():
        ids = groups[r.wave]
        assert r.onset == abs(r.wave) and r.side == np.sign(r.wave)
        assert all(by_id[j].wave == r.wave for j in ids)
        assert r.absent == base.isdisjoint(ids)
        part = [candidates[j] for j in ids if j in candidates]
        pos = bisect_right(times, r.onset)
        assert r.near == (pos > 0 and times[pos-1] >= r.onset-60*MINUTE)
        assert r.same_window == any(a.lead == 'sent' for a in part)
        for delay in [15, 89]:
            d = str(delay)
            timely = {j for j in ids if by_id[j].t+delay*1000 <= r.onset-600000
                      and getattr(by_id[j], 'second'+d) == r.side}
            assert all(getattr(by_id[j], 'valid'+d) == (j in timely) for j in ids)
            assert getattr(r, 'usable'+d) == any(by_id[j].ready for j in timely)
            good = [a for a in part if a.j in timely]
            assert getattr(r, 'candidate'+d) == any(a.raw for a in good)
            sent = [a for a in good if a.lead == 'sent']
            assert getattr(r, 'aligned'+d) == bool(sent)
            clocks = {'old': [a for a in good if a.old], 'lead': sent,
                      'free': [a for a in good if a.free == 'sent']}
            for rule in ('old','lead','retime','redirect','free'):
                clock = dict(retime='lead', redirect='old').get(rule, rule)
                first = min((a.t for a in clocks[clock] if (
                    a.dual if rule in ('old','retime') else a.signal) == r.side), default=0)
                if rule == 'old':
                    assert (getattr(r, 'old'+d) == 'hit') == bool(first)
                else:
                    assert getattr(r, rule+d) == bool(first)
                if delay == 15 and rule in ('old','lead'):
                    assert first == getattr(r, rule+'_ms')
    assert len(coverage) == 6
    for r in coverage.itertuples():
        d = str(r.delay)
        f = w[w['usable'+d]]
        if r.side:
            f = f[f.side == r.side]
        def ids(mask):
            return set(f.wave[mask])
        base = ids(f['old'+d] == 'hit')
        new = ids(f['lead'+d])
        reached = ids(f['aligned'+d])
        possible = ids(f['candidate'+d])
        absent = ids(f.absent)
        assert new <= reached <= possible
        eq([len(f), len(base), len(new), len(new-base), len(base-new), len(f)-len(new),
            len(f)-len(possible), len(possible-reached), len(reached-new), len(absent),
            len(absent & new), len(ids(f.near)-ids(f.same_window)),
            sum(f['free'+d]), sum(f['retime'+d]), sum(f['redirect'+d])],
           [r.usable, r.old, r.lead, r.gained, r.lost, r.missed, r.no_eligible_candidate,
            r.blocked, r.wrong, r.original_absent, r.recovered_absent, r.nearby_unmatched,
            r.free, r.retime, r.redirect])


def intervals(b, w, row):
    n = 13 if row.year == 2026 else 52
    counts = np.zeros((n, 3), dtype=int)
    common = []
    for r in w[w.usable15].itertuples():
        week = (r.onset-int(b.t.iat[START])+STEP)//(7*D*STEP)
        counts[week] += [1, int(r.old_ms != 0), int(r.lead_ms != 0)]
        if r.old_ms and r.lead_ms:
            common.append((r.old_ms-r.lead_ms)/MINUTE)
    gap = np.asarray(common)
    eq([row.common, row.same, row.earlier, row.later, row.median_extra],
       [len(gap), sum(gap == 0), sum(gap > 0), sum(gap < 0), np.median(gap) if len(gap) else np.nan])
    den, old, new = counts.sum(axis=0)
    eq([row.usable, row.old, row.lead, row.change, row.delta], [den, old, new, new-old, (new-old)/den])
    freq = np.zeros((10000, n), dtype=int)
    for idx in np.random.default_rng(2310).integers(0, n, size=freq.shape).T:
        freq[np.arange(len(freq)), idx] += 1
    total, a, b0 = (freq@counts).T
    pct = .625 if row.venue == 'okx' and row.year < 2026 else 2.5
    valid = total != 0
    eq(np.percentile((b0-a)[valid]/total[valid], [pct, 100-pct]), [row.low, row.high])
    eq([row.level, row.discarded], [1-2*pct/100, sum(~valid)])


def run(out):
    pin('FORECASTS', 'RESULTS')
    tables = {p.name.split('.')[0]:read(p) for p in (HERE/'results').glob('*.csv*')}
    tables.update(raw=read(HERE/'predictions/calls.csv.gz'), old=read(WAVE/'calls.csv.gz'),
                  members=read(WAVE/'results/members.csv.gz'), baseline=read(WAVE/'results/summary.csv'))
    rows = []
    for k, y in GROUPS:
        def take(key):
            t = tables[key]
            return t[(t.venue == k) & (t.year == y)].reset_index(drop=True)
        b, m, valid, x = market(k, y)
        q, w, legs, raw, members = map(take, ['issues', 'waves', 'legs', 'raw', 'members'])
        rows_kept = raw[raw.old | raw.lead.eq('sent') | raw.free.eq('sent')]
        pd.testing.assert_frame_equal(q[raw.columns], rows_kept.reset_index(drop=True))
        np.testing.assert_array_equal(q.complete, valid[q.j])
        labels(b, m, valid, x, members)
        validate_waves(raw, w, members, take('old'), take('coverage'))
        intervals(b, w, take('paired').iloc[0])
        charges(b, k, y, q[q.complete], legs)
        table, base = take('summary'), take('baseline')
        audit_issues(q, legs, table, members)
        for col in table.columns[3:]:
            eq(table.loc[table.rule == 'old', col], base.loc[base.rule == 'old', col])
        rows.append(dict(venue=k, year=y, windows=len(members), waves=len(w), distinct=len(q),
                         incomplete=sum(~q.complete), legs=len(legs), fills=sum(legs['fill'])))
        print(k, y, 'wave, cost, baseline and interval checks OK', flush=True)
    pd.DataFrame(rows).to_csv(out, index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
