"""Count same-trade hits. Use blocks of calendar days, not independent bar trials."""
from d5_model import D, STEP, HORIZONS, np, pd


def ratio(k, n):
    return k/n if n else np.nan


def paired_intervals(g, keep, days, block):
    # Each draw uses the same resampled days for the candidate and every control.
    keys = np.asarray(days, dtype=int)
    target = g.actual.to_numpy()
    hit = (g.d5.to_numpy()==target).astype(int)
    base = (g.d1.to_numpy()==target).astype(int)
    trend = g.trend.to_numpy()
    plan = np.column_stack((keep, keep*hit, keep*base, keep*(target*trend < 0),
                            keep*(target*trend > 0), keep*(target > 0), keep*(target < 0),
                            hit, np.ones(len(g), dtype=int)))
    grouped = pd.DataFrame(plan).groupby(keys).sum()
    day = grouped.reindex(range(keys.min(),keys.max()+1), fill_value=0).to_numpy()
    n = len(day)
    rng = np.random.default_rng(2305)
    ix = rng.integers(0, n, size=(10000, (n+block-1)//block, 1))
    indices = ((ix+np.arange(block))%n).reshape(len(ix),-1)[:,:n]
    weights = np.zeros((len(ix), n), dtype='int32')
    np.add.at(weights,(np.arange(len(ix))[:, None], indices),1)
    den, good, old, fade, follow, up, down, total, all_n = (weights @ day).T
    valid = den > 0
    intervals = {'draws': int(valid.sum())}
    if not valid.any():
        return intervals
    diff = {'delta':(good-old), 'vs_fade':(good-fade),
            'vs_best':(good-np.maximum.reduce([old, fade, follow, up, down])),
            'vs_all':(good-total*den/all_n)}
    for name, values in diff.items():
        l, r = np.quantile(values[valid]/den[valid], [.025, .975])
        intervals[name+'_lo'], intervals[name+'_hi'] = l, r
    return intervals


def describe(g, mask):
    s = g.loc[mask]
    n = len(s)
    actual = s.actual.to_numpy()
    d5 = s.d5.to_numpy()
    d1 = s.d1.to_numpy()
    hit = actual==d5
    old = actual==d1
    result = dict(n=n, coverage=ratio(n,len(g)), d5=hit.sum(), d1=old.sum(),
                  rate=ratio(hit.sum(),n), reference=ratio(old.sum(),n),
                  delta=ratio(hit.sum()-old.sum(),n), fixed=(hit & ~old).sum(),
                  broken=(~hit & old).sum(), changes=(d5!=d1).sum(), flat=(actual==0).sum(),
                  trend=((s.trend*actual)>0).sum(), fade=((s.trend*actual)<0).sum())
    for direction, label in ((1, 'up'), (-1, 'down')):
        a = actual==direction
        result[label] = a.sum()
        for name, pred in (('d5',d5), ('d1',d1)):
            call = pred==direction
            key = name+'_'+label
            right = (a & call).sum()
            result[key+'_calls'] = call.sum()
            result[key+'_correct'] = right
            result[key+'_recall'] = ratio(right,a.sum())
            result[key+'_precision'] = ratio(right,call.sum())
    if result['d5']-result['d1'] != result['fixed']-result['broken']:
        raise ValueError('inconsistent counts')
    return result


def summarize(frame, block):
    rows = []
    for h in HORIZONS:
        g = frame.loc[frame.h==h].reset_index(drop=True)
        if not len(g) or not np.all(g.t.diff().iloc[1:]>0):
            raise ValueError('empty, unordered or repeated positions')
        if not (g.d5.isin([-1,1]).all() and g.d1.isin([-1,1]).all() and
                g.actual.isin([-1,0,1]).all() and g.strong.isin([True,False]).all()):
            raise ValueError('missing decision or label')
        days = (g.t-STEP)//(D*STEP)
        strong = g.strong.to_numpy(dtype=bool)
        nonoverlap = ((g.t-g.t.iat[0]) % (h*60_000) == 0).to_numpy()
        for name, keep in (('all', np.ones(len(g), bool)), ('strong', strong),
                           ('ordinary',~strong), ('separate',nonoverlap),
                           ('separate_strong',nonoverlap & strong)):
            row = dict(h=h, group=name, **describe(g,keep))
            if name in ('all','strong'):
                row.update(paired_intervals(g,keep,days,block))
            rows.append(row)
    return rows


def gates(summary):
    def row(period, h, group):
        rows = summary[(summary.period==period) & (summary.h==h) & (summary.group==group)]
        if len(rows)!=1:
            raise ValueError('missing or duplicate validation row')
        return rows.iloc[0]
    def gate(h):
        long, new = (row(p,h,'all') for p in ('archive','recent'))
        primary = (long.delta>0 and new.delta>0 and long.d5_up_recall>.5 and long.d5_down_recall>.5)
        emphasize = True
        for p, all_row in (('archive',long),('recent',new)):
            s = row(p,h,'strong')
            emphasize &= s.coverage>=.10 and s.delta>0 and s.rate>all_row.rate
        return dict(primary=bool(primary), emphasize=bool(emphasize))
    return [gate(h) for h in HORIZONS]
