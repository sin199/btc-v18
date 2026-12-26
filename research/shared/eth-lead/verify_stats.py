"""Recompute EL01 output tables from the independent per-grid ledger."""
import itertools
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
START = 1701475200000
BENCH = ['always_up', 'always_down', 'follow', 'reverse', 'btc_flow']
SIDES = [0, 1, -1]
MONTHS = [str(p) for p in pd.period_range('2023-12', '2026-11', freq='M')]


def compare(name, keys, rows):
    given = pd.read_csv(ROOT / 'stats' / (name + '.csv'))
    expect = pd.DataFrame(rows)
    assert not expect.duplicated(keys).any() and not given.duplicated(keys).any()
    assert set(given.columns) == set(expect.columns), name
    a = expect.set_index(keys).sort_index()
    b = given.set_index(keys).sort_index()
    pd.testing.assert_index_equal(a.index, b.index)
    for column in a:
        if pd.api.types.is_numeric_dtype(a[column]):
            np.testing.assert_allclose(a[column], b[column], rtol=0, atol=1e-9, err_msg=name + '.' + column)
        else:
            assert a[column].equals(b[column]), (name, column)
    return len(given)


def scores(data, h):
    # Construct all comparisons from signs instead of trusting hit flags.
    y = np.sign(data['exit' + str(h)] - data.entry).to_numpy()
    targets = [data.side, 1, -1, data.btc, -data.btc, data.flow]
    a = pd.DataFrame({k: (y * z > 0).astype(int)
                      for k, z in zip(['correct'] + BENCH, targets)}, index=data.index)
    np.testing.assert_array_equal(a.correct, data['right' + str(h)])
    a['n'] = 1
    a['flat'] = (y == 0).astype(int)
    a['unavailable'] = np.isnan(y).astype(int)
    for column in ['gross', 'net', 'stress']:
        a[column] = data[column + str(h)]
    a['net_count'] = a.net.notna().astype(int)
    a['paid'] = (data['fund' + str(h)].fillna(0) != 0).astype(int)
    a['flagged'] = data.flagged
    return a


def aggregate(a):
    info = a.sum().to_dict()
    for key in ('gross', 'net', 'stress', 'correct'):
        info['accuracy' if key == 'correct' else key] = a[key].mean()
    return info


def intervals(f, values, rng):
    weeks = (f.t - START) // (7 * 86400000)
    assert weeks.between(0, 156).all()
    keys = ['n', 'correct'] + BENCH
    weekly = values[keys].groupby(weeks).sum().reindex(range(157), fill_value=0).to_numpy()
    whole = weekly.sum(axis=0)
    best = np.argmax(whole[2:])
    draws = np.empty((10000, 2))
    # Re-add each sampled week's integer counts before dividing by total alerts.
    for i in range(0, 10000, 500):
        x = weekly[rng[i:i+500]].sum(axis=1)
        assert (x[:, 0] > 0).all()
        draws[i:i+500, 0] = x[:, 1] / x[:, 0]
        draws[i:i+500, 1] = (x[:, 1] - x[:, 2:].max(axis=1)) / x[:, 0]
    lo, hi = np.percentile(draws, [2.5, 97.5], axis=0)
    return dict(n=whole[0], accuracy=whole[1]/whole[0], best=BENCH[best],
                delta=(whole[1]-whole[2+best])/whole[0], low=lo[0], high=hi[0],
                delta_low=lo[1], delta_high=hi[1])


def check():
    f = pd.read_csv(ROOT / 'results/ledger.csv.gz')
    assert not f.duplicated(['delay', 't']).any()
    assert f.t.min() >= START and (f.t % 900000 == 0).all()
    time = pd.to_datetime(f.t, unit='ms', utc=True)
    f['month'] = time.dt.strftime('%Y-%m')
    f['period'] = (time.dt.year - (time.dt.month < 12)).astype(str)
    f['can'] = f['first'].isin([1, -1]) & f.lead.ge(5) & f.late.eq(0)
    np.testing.assert_array_equal(f.can, f.opportunity)
    np.testing.assert_array_equal(f.can & f['first'].eq(f.side), f.strict)
    rng = np.random.default_rng(261226).integers(0, 157, size=(10000, 157))
    rows, months, missed, leads, ci = [], [], [], [], []
    for d, m in itertools.product([1, 5], ['alert', 'raw_alert']):
        k = dict(delay=d, method=m)
        x = f[f.delay.eq(d)]
        assert (x[m] <= x.candidate).all()
        for s in SIDES:
            w = x if not s else x[x.side.eq(s)]
            sel = w[w[m].eq(1)]
            candidates = w[w.candidate.eq(1)]
            events = x[x.can] if not s else x[x.can & x['first'].eq(s)]
            reported = events[events[m].eq(1)]
            ahead = reported[reported.side.eq(reported['first'])]
            leads.append(dict(**k, move=s, alerts=len(sel), late=sel.late.sum(),
                              ambiguous=sel['first'].eq(2).sum(), no_touch=sel['first'].eq(0).sum(),
                              unknown=sel['first'].eq(3).sum(), all_opportunities=len(events),
                              caught=len(ahead), opposite=len(reported)-len(ahead),
                              missed=len(events)-len(reported),
                              correct_at_30_and_early=ahead.right30.sum(), median_lead=ahead.lead.median()))
            for h in [15, 30, 60]:
                key = dict(**k, side=s, h=h)
                a = scores(sel, h)
                subsets = {'all': a, 'unflagged': a[a.flagged.eq(0)]}
                subsets.update({p: a.loc[sel.period.eq(p)] for p in ('2023', '2024', '2025')})
                for label, part in subsets.items():
                    rows.append(dict(**key, period=label, **aggregate(part)))
                correct = scores(candidates, h).correct
                missed.append(dict(**key, candidates=len(correct), selected=len(a),
                                   correct=a.correct.sum(), skipped=len(correct)-len(a),
                                   skipped_correct=correct.loc[candidates[m].eq(0)].sum()))
                if h != 30:
                    continue
                ci.append(dict(**key, **intervals(sel, a, rng)))
                if not s:
                    for month in MONTHS:
                        subset = sel[sel.month.eq(month)]
                        months.append(dict(**k, h=h, month=month, full=int(month!='2023-12'),
                                           long_n=(subset.side>0).sum(), short_n=(subset.side<0).sum(),
                                           early=subset.strict.sum(), **aggregate(a.loc[subset.index])))
    results = {}
    key = ['delay', 'method', 'h', 'side']
    results['summary'] = compare('summary', key+['period'], rows)
    results['calendar'] = compare('calendar', ['delay', 'method', 'h', 'month'], months)
    results['skipped'] = compare('skipped', key, missed)
    results['lead'] = compare('lead', ['delay', 'method', 'move'], leads)
    results['intervals'] = compare('intervals', key, ci)
    main = {r['side']:r for r in ci if r['method']=='alert' and r['delay']==1}
    late = next(r for r in ci if r['method']=='alert' and r['delay']==5 and r['side']==0)
    tests = {'at_least_720': main[0]['n']>=720,
             'both_at_least_100': min(main[s]['n'] for s in (1, -1))>=100,
             'all_at_least_70pct': min(r['accuracy'] for r in main.values())>=.70,
             'over_best_low_positive': main[0]['delta_low']>0,
             'over_best_after_5m': late['delta']>0}
    results['checks'] = compare('checks', ['test'], [dict(test=k, passed=v) for k,v in tests.items()])
    return dict(ledger_rows=len(f), checked_rows=results, draws=10000, weeks=157, seed=261226)


if __name__ == '__main__':
    assert __debug__
    result = check()
    with Path(sys.argv[1]).open('x') as stream:
        print(json.dumps(result, sort_keys=True, indent=2), file=stream)
    print(result)
