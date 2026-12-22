"""Evaluate locked budgets against one fixed market denominator. No model selection."""
from clocks_wave import (HERE, Path, sys, D, H, MINUTE, START, GROUPS, POLICIES,
                         np, pd, market, pinned, read)
from waves import windows, cluster, annotate, coverage, compare, OTHERS
from score import legs_for


def score_issues(k, y, b, valid, raw, sample):
    issued = raw[(raw[POLICIES] == 'sent').any(axis=1)].copy()
    issued['complete'] = valid[issued.j]
    cols = ['j', 'wave', 'touch', 'second15', 'second89', 'valid15', 'valid89']
    q = issued.merge(sample[cols], on='j', how='left', validate='1:1')
    q['wave'] = q.wave.fillna(0).astype('int64')
    for delay in (15, 89):
        v = q[f'valid{delay}'].eq(True)
        q[f'y{delay}'] = np.where(v, np.sign(q.wave), 0)
    q['point'] = np.where((q.touch >= q.t+11*MINUTE) &
                          (q.second15 == np.sign(q.wave)), np.sign(q.wave), 0)
    q = q.drop(columns=cols[2:])
    legs = legs_for(k, y, b, q[q.complete])
    rows = []
    for key in POLICIES+OTHERS:
        policy = key if key in POLICIES else 'old'
        f = q[q[policy] == 'sent'].copy()
        if key == 'long' or key == 'short':
            f['side'] = 1 if key == 'long' else -1
        else:
            f['side'] = f['dual'] if key in POLICIES else f[key]
        h = f.merge(legs, on=['venue','year','t','j','side'], how='left', validate='1:1')
        assert (h.status.notna() == h.complete).all()
        for s in [0, 1, -1]:
            p = h[h.side == s] if s else h
            hit = p.y15.eq(p.side)
            later = p.y89.eq(p.side)
            yes = p.y15.ne(0)
            rows.append(dict(rule=key, side=s, sent=len(p), complete=sum(p.complete),
                  early_hours=sum(p.j%D < 96), late_hours=sum(p.j%D >= 192),
                  point_hit=sum(p.point == p.side), eligible=sum(yes), hit=sum(hit),
                  rate=hit.mean(), conditional=hit[yes].mean(), waves=p.wave[hit].nunique(),
                  hit89=sum(later), waves89=p.wave[later].nunique(), hit90=0,
                  lead=(p.wave.abs()[hit]-p.t[hit]).median()/MINUTE-.25,
                  fills=sum(p['fill'].eq(True)), joint=sum(hit & p.target.eq(True)),
                  funded=p.funded.mean(), stress=p.stress_funded.mean(),
                  per_alert=p.funded.fillna(0.).mean() if p.complete.all() else np.nan))
    return q, legs, rows


def run(out):
    pinned('CALLS')
    all_raw = read(HERE/'calls.csv.gz')
    frames = {name: [] for name in ('waves', 'members', 'issues', 'legs')}
    cover, paired, summary, data = [], [], [], []
    for k, y in GROUPS:
        b, m, valid, x = market(k, y)
        w = windows(b, m, valid, x)
        meta = dict(venue=k, year=y)
        raw = all_raw[(all_raw.venue == k) & (all_raw.year == y)]
        data.append(dict(**meta, start_ms=b.t.iat[START]-300000, end_ms=b.t.iat[-1],
                  total=len(b)-START-H, complete=sum(valid[START:]), members=len(w),
                  raw=len(raw), ready=sum(w.ready)))
        for width in (15, 60, 30):
            g, a = annotate(w, raw, width)
            cover.extend(dict(**meta, **r) for r in coverage(g, width))
        paired.append(dict(**meta, **compare(g, k, y, b.t.iat[START]-300000)))
        issued, legs, rows = score_issues(k, y, b, valid, raw, a)
        for r in rows:
            if not r['side']:
                for d in [15, 89]:
                    key = r['rule']
                    v = g[f'{key}{d}']
                    n = sum(v == 'hit') if key in POLICIES else sum(v)
                    assert r['waves' if d == 15 else 'waves89'] == n
            summary.append(dict(**meta, **r))
        for key, frame in [('waves', g), ('members', a), ('issues', issued), ('legs', legs)]:
            frames[key].append(frame.assign(**meta))
        print(k, y, len(w), len(g), int(sum(g.usable15)), 'old/pace', paired[-1]['old'],
              paired[-1]['pace'], 'incomplete', sum(~issued.complete), flush=True)
    out.mkdir(parents=True, exist_ok=False)
    for name, parts in frames.items():
        pd.concat(parts, ignore_index=True).to_csv(out/(name+'.csv.gz'), index=False,
                           compression=dict(method='gzip', mtime=0, compresslevel=5))
    for name, rows in [('coverage', cover), ('paired', paired), ('summary', summary), ('data', data)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'), index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
