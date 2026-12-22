"""Score all directions on identical historical alerts, market waves and simulated fills."""
from fit_labels import HERE, LEAD, Path, sys, D, GZIP, TARGETS, np, pd, pin, read
from forecast import START, MINUTE, WAVE

KEY = ['venue','year','j','t']
MODELS = ('dual', *TARGETS, 'hour','long','short')


def assemble():
    calls = read(HERE/'predictions/calls.csv.gz')
    prices = read(LEAD/'receipt/prices.csv.gz').query('old')
    issued = read(LEAD/'results/issues.csv.gz').query('old')
    prior = read(WAVE/'calls.csv.gz').query("old == 'sent'")
    assert len(calls) == len(prices) == len(issued) == len(prior) == 6087
    q = calls.drop(columns='hour').merge(prior[KEY+['hour']], on=KEY, validate='1:1')
    q = q.merge(prices[KEY+['week']+[c for c in prices if c.startswith(('r15_', 'r89_'))]],
                on=KEY, validate='1:1')
    q = q.merge(issued[KEY+['wave','y15','y89','complete']].rename(columns={'wave':'wave_id'}), on=KEY, validate='1:1')
    assert len(q) == len(calls) and q.complete.all()
    assert q.week.eq((q.j-START)//(7*D)).all()
    q['long'], q['short'] = 1, -1
    return q


def summary(q, ledger):
    for model in MODELS:
        case = q.assign(side=q[model]).merge(ledger, on=KEY+['side'], validate='1:1')
        assert len(case) == len(q)
        for side in (0,1,-1):
            f = case if side == 0 else case[case.side == side]
            # Split by sent direction. Actual-wave-side capture is reported separately.
            rec = dict(model=model, side=side, sent=len(f),
                       fills=sum(f['fill']), targets=sum(f.target), funded=f.funded.mean(),
                       stress=f.stress_funded.mean(), funded_per_alert=f.funded.fillna(0).mean())
            rec['mean_lead_min'] = ((abs(f.wave_id[f.y15 == f.side])-f.t[f.y15 == f.side])/MINUTE-.25).mean()
            for delay in (15,89):
                y = f['y'+str(delay)]
                hit = y.eq(f.side)
                rec.update({f'eligible{delay}':sum(y != 0), f'early{delay}':sum(hit),
                            f'waves{delay}':f.wave_id[hit].nunique()})
                for horizon in (30,45,60):
                    val = f[f'r{delay}_{horizon}']*f.side
                    rec[f'right{delay}_{horizon}'] = sum(val > 0)
                    rec[f'rate{delay}_{horizon}'] = (val > 0).mean()
                    rec[f'mean_bp{delay}_{horizon}'] = val.mean()
            rec['right90_60'] = 0
            yield rec


def coverage(q, all_waves):
    assert all_waves.wave.is_unique
    for delay in (15,89):
        gold = all_waves[all_waves[f'usable{delay}']]
        chosen = q[q[f'y{delay}'] != 0]
        truth = chosen[f'y{delay}']
        for side in (0,1,-1):
            denominator = gold if side == 0 else gold[gold.side == side]
            group = chosen[truth.eq(side)] if side else chosen

            def first(model):
                correct = group[group[f'y{delay}'].eq(group[model])]
                return correct.groupby('wave_id').t.min()

            base = first('dual')
            for model in MODELS:
                new = first(model)
                both = base.index.intersection(new.index)
                lag = (base.loc[both]-new.loc[both])/MINUTE
                assert new.index.isin(denominator.wave).all()
                yield dict(delay=delay, side=side, model=model, usable=len(denominator),
                           hit=len(new), missed=len(denominator)-len(new),
                           gained=len(new.index.difference(base.index)), lost=len(base.index.difference(new.index)),
                           earlier=sum(lag > 0), same=sum(lag == 0), later=sum(lag < 0),
                           median_extra=lag.median())


def compare(f, a, b):
    y = f.r15_60.to_numpy()
    old = f[b].values*y
    new = f[a].values*y
    gain = (new > 0) & ~(old > 0)
    loss = (old > 0) & ~(new > 0)
    d = gain.astype(int)-loss
    swap = f[a] != f[b]
    rows = dict(model=a, base=b, n=len(f), flips=sum(swap), gain=sum(gain),
                loss=sum(loss), unresolved=sum(swap)-sum(gain)-sum(loss), delta=d.mean())
    for s,name in [(1,'up'),(-1,'down')]:
        rows[f'{name}_gain'] = sum(gain & (np.sign(y) == s))
        rows[f'{name}_loss'] = sum(loss & (np.sign(y) == s))
    tails = [.0125,.9875] if b == 'window' else [.025,.975]
    if f.year.nunique() > 1:
        sums = np.zeros((10000,2), dtype=np.int64)
        rng = np.random.default_rng(2312)
        for year in sorted(f.year.unique()):
            week = f.year.eq(year).to_numpy()
            z = np.zeros((52,2), dtype=int)
            np.add.at(z, f.week.to_numpy()[week], np.column_stack([np.ones(sum(week),int), d[week]]))
            take = rng.integers(52,size=(10000,52))
            sums += z[take].sum(axis=1)
        val = sums[:,1]/sums[:,0]
        rows['low'],rows['high'] = np.quantile(val,tails)
        rows['level'] = tails[1]-tails[0]
    return rows


def run(out):
    pin('PREDICTIONS')
    issues = assemble()
    legs = read(LEAD/'results/legs.csv.gz').merge(issues[KEY], on=KEY, validate='m:1')
    assert len(legs) == 2*len(issues)
    waves = read(WAVE/'results/waves.csv.gz')
    records, counts, paired = [], [], []
    for k in ('okx','bn'):
        for year in (2022,2023,2024,2025,2026,0):
            yes = lambda f: (f.venue == k) & (f.year.eq(year) if year else f.year.lt(2026))
            q, l, w = [f[yes(f)] for f in (issues,legs,waves)]
            meta = dict(venue=k,year=year)
            records.extend(dict(**meta, **r) for r in summary(q,l))
            counts.extend(dict(**meta, **r) for r in coverage(q,w))
            pairs = [('wave','window'), ('expiry','window'), ('wave','dual'),
                     ('window','dual'), ('expiry','dual')]
            paired.extend(dict(**meta, **compare(q,a,b)) for a,b in pairs)
    out.mkdir(parents=True, exist_ok=False)
    issues.to_csv(out/'issues.csv.gz', index=False, compression=GZIP)
    for name,data in [('summary',records),('coverage',counts),('paired',paired)]:
        pd.DataFrame(data).to_csv(out/f'{name}.csv',index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
