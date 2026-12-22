"""Score locked acting decisions, kept-wave counts, cost sensitivity and weekly comparisons."""
from replay import (HERE, LEAD, WAVE, KEY, Path, sys, GROUPS, D, START, np, pd, read,
                    ledger, pin, GZIP)

RULES = ('all','cap','learn','hour','short','wait5')


def replay():
    past = read(HERE.parent/'labels-test/results/issues.csv.gz')
    frozen = read(HERE/'actions.csv.gz')
    existing = read(LEAD/'results/legs.csv.gz')
    parts = []
    for venue,year in GROUPS:
        q = ledger(venue,year,past).query('test').merge(frozen,on=KEY+['dual','week','bucket1','bucket2'],validate='1:1')
        p = past[KEY+['wave_id','y15','y89','r15_60','r89_60']]
        q = q.merge(p,on=KEY,validate='1:1')
        assert len(q) == len(frozen[(frozen.venue==venue) & (frozen.year==year)])
        np.testing.assert_allclose(q[['gross1','gross2']],q[['r15_60','r89_60']],rtol=0,atol=1e-10)
        prior = existing.rename(columns={'side':'dual','funded':'legacy_funded','stress_funded':'legacy_stress'})
        cols = KEY+['dual','legacy_funded','legacy_stress','status']
        parts.append(q.merge(prior[cols],on=KEY+['dual'],validate='1:1'))
    return pd.concat(parts,ignore_index=True)


def exposure(q, delay, rule):
    lag = {15:1,89:2}[delay]
    take = q[f'{rule}{lag}'] if rule in ('learn','cap') else np.ones(len(q),bool)
    side = q.hour if rule=='hour' else (-1 if rule=='short' else q.dual)
    k = 5 if rule=='wait5' else lag
    gross = side*q[f'gross{k}']
    funded_gross = gross-side*q[f'fund{k}']
    late = k+1 if k<5 else k
    late_gross = side*q[f'gross{late}']
    # Startup coverage is evaluated only at its comparable 15s or 89s clock.
    wave = q[f'y{delay}'].eq(side) & take if rule!='wait5' else None
    return q.assign(acted=take,side=side,right=(gross>0)&take, gross=gross,
           net=funded_gross-q[f'fee{k}'], stress=funded_gross-q[f'cost{k}'],
           extra_net=late_gross-side*q[f'fund{late}']-q[f'fee{late}'],
           extra_right=(late_gross>0)&take, early=wave)


def summary(q):
    for d in (15,89):
        for rule in RULES:
            p = exposure(q,d,rule)
            for side in (0,1,-1):
                f = p if side==0 else p[p.side==side]
                g = f[f.acted]
                n, kept = len(f),len(g)
                wave = len(set(g.wave_id[g.early])) if rule!='wait5' else None
                yield dict(delay=d,rule=rule,side=side,n=n,acted=kept,kept=kept/n if n else np.nan,
                           right=sum(g.right),acc=g.right.mean(),extra_acc=g.extra_right.mean(),waves=wave,
                           gross=g.gross.mean(),net=g.net.mean(),per_alert=sum(g.net)/n if n else np.nan,
                           stress=g.stress.mean(),extra_net=g.extra_net.mean())


def coverage(q, eligible):
    for d in (15,89):
        for direction in (0,1,-1):
            w = eligible[eligible[f'valid{d}'] & (eligible.side.eq(direction) if direction else True)]
            gold = set(w.wave)
            f = q if direction == 0 else q[q[f'y{d}']==direction]
            original = set(f.wave_id[f[f'y{d}'].eq(f.dual)])
            assert original <= gold
            for rule in ('all','cap','learn'):
                p = exposure(f,d,rule)
                kept = set(p.wave_id[p.early])
                assert kept <= original
                yield dict(delay=d,side=direction,rule=rule,waves=len(gold),original=len(original),
                           captured=len(kept),lost=len(original-kept),missed=len(gold-kept))


def by_bucket(q):
    for delay,lag in [(15,1),(89,2)]:
        f = exposure(q,delay,'all')
        for (bucket,side),g in f.groupby([f'bucket{lag}','side']):
            yield dict(delay=delay,bucket=bucket,side=side,alerts=len(g),right=sum(g.right),
                       early=sum(g.early),waves=g.wave_id[g.early].nunique(),net=g.net.mean(),gross=g.gross.mean())
        for bucket,g in f.groupby(f'bucket{lag}'):
            yield dict(delay=delay,bucket=bucket,side=0,alerts=len(g),right=sum(g.right),
                       early=sum(g.early),waves=g.wave_id[g.early].nunique(),net=g.net.mean(),gross=g.gross.mean())


def resample(groups):
    rng = np.random.default_rng(2313)
    totals = np.zeros((10000,groups[0].shape[1]),float)
    for matrix in groups:
        take = rng.integers(len(matrix),size=(len(totals),len(matrix)))
        totals += matrix[take].sum(axis=1)
    return totals


def compare(q):
    for delay,lag in [(15,1),(89,2)]:
        base = exposure(q,delay,'all')
        cap = exposure(q,delay,'cap')
        # Conditional random average with fixed numbers per week and direction.
        g = base.assign(taken=cap.acted,actual_net=np.where(cap.acted,cap.net,0),
                        actual_right=cap.right.astype(int))
        matrix, sums = [],[]
        for year, sample in g.groupby('year'):
            week = np.zeros((52 if year<2026 else 13,6))
            for (k,_),b in sample.groupby(['week','side']):
                n = b.taken.sum()
                week[k] += [len(b),b.actual_net.sum()-b.net.sum(),n,
                            b.actual_net.sum()-n*b.net.mean(),
                            b.actual_right.sum()-n*b.right.mean(),b.actual_net.sum()]
            matrix.append(week[60//7:])
            sums.append(week.sum(axis=0))
        n,delta,kept,random_net,random_hits,net = np.sum(sums,axis=0)
        t = resample(matrix)
        nonempty = t[:,0]>0
        bounds = np.quantile(t[nonempty,1]/t[nonempty,0],[.025,.975])
        enough = t[:,2]>0
        random = np.quantile(t[enough,3]/t[enough,2],[.025,.975])
        yield dict(delay=delay,alerts=int(n),acted=int(kept),delta=delta/n,low=bounds[0],high=bounds[1],
                   discarded=int(sum(~nonempty)),net=net/kept,vs_random_net=random_net/kept,random_low=random[0],random_high=random[1],
                   vs_random_right=random_hits,expected_right=int(cap.right.sum())-random_hits)


def run(out):
    pin('ACTIONS')
    q = replay()
    members = read(WAVE/'results/members.csv.gz')
    eligible = members[members.ready & members.j.ge(START+60*D)]
    tables = {key:[] for key in ('summary','coverage','paired','buckets','legacy')}
    for venue in ('okx','bn'):
        for year in (2022,2023,2024,2025,2026,0):
            def in_group(f):
                return f[(f.venue==venue) & (f.year.eq(year) if year else f.year.lt(2026))]
            f = in_group(q)
            groups = dict(summary=summary(f),coverage=coverage(f,in_group(eligible)),
                          paired=compare(f),buckets=by_bucket(f))
            meta = dict(venue=venue,year=year)
            for name,rows in groups.items():
                tables[name].extend(dict(**meta,**r) for r in rows)
            tables['legacy'].append(dict(**meta,alerts=len(f),fills=int(f.legacy_funded.notna().sum()),
                                          net=f.legacy_funded.mean(),stress=f.legacy_stress.mean()))
    out.mkdir(parents=True,exist_ok=False)
    q.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for name,items in tables.items():
        pd.DataFrame(items).to_csv(out/f'{name}.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
