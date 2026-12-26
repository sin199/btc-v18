"""Month-paired resampling with shared clocks and a reselected strongest comparator in each draw."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from score import load, sides, BLOCKS, LAGS, UNIVERSE, CONTROLS, save

SEED = 26122601
N = 10_000


def paired(a, signs, obs, out):
    summaries, months = [], []
    for period in ('primary','early'):
        low, high = BLOCKS[period]
        use = (a.t.values>=low)&(a.t.values<high)
        ids = pd.to_datetime(a.t[use],utc=True,unit='ms').dt.strftime('%Y-%m')
        calendar, code = np.unique(ids.values, return_inverse=True)
        m = len(calendar)
        assert m == (36 if period=='primary' else 12)
        rng = np.random.default_rng(SEED)
        idx = rng.integers(0,m,size=(N,m))
        weight = np.zeros((N+1,m), dtype='int64')
        weight[0,:] = 1
        np.add.at(weight,(np.arange(1,N+1)[:,None],idx),1)
        assert (weight.sum(1)==m).all()
        def rates(clock, model, raw):
            take = (a[clock+'_act'].values==1)&use
            member = take[use]
            n = np.bincount(code[member],minlength=m)
            good = raw[use]&member
            correct = np.bincount(code[good],minlength=m)
            count = weight@n
            assert np.all(count>0)
            for i,mon in enumerate(calendar):
                months.append(dict(month=mon,lag=d,clock=clock,predictor=model,n=int(n[i]),
                                   correct=int(correct[i])))
            return (weight@correct)/count
        for d in LAGS:
            hit = {key:(signs[key]*obs[d]['movement']>0) for key in UNIVERSE}
            r = {key:rates('R', key, hit[key]) for key in UNIVERSE}
            g = {key:rates('G', key, hit[key]) for key in UNIVERSE}
            candidates = np.stack([r[k] for k in CONTROLS])
            best = candidates.max(0)
            strongest = ','.join(k for k in CONTROLS if r[k][0]==best[0])
            judgment = .5*((r['R']-r['G'])+(g['R']-g['G']))
            own = r['R']-g['G']
            estimates = {'direction':judgment,'over_best':r['R']-best,'clock':own-judgment,
                         'own_gap':own,'on_R':r['R']-r['G'],'on_G':g['R']-g['G'],
                         'R_rate':r['R'],'G_rate':g['G'],'coin_on_R':r['R']-r['A'],
                         'coin_on_G':g['G']-g['U'],'G_minus_fade':g['G']-g['fade'],
                         'G_minus_simple':g['G']-np.max([g[k] for k in CONTROLS[4:]],axis=0)}
            for name, batch in estimates.items():
                lo,hi = np.quantile(batch[1:],[.0125,.9875])
                summaries.append(dict(period=period, lag=d, name=name,
                     primary_test=int(period=='primary' and d==2 and name in ('direction','over_best')),
                     estimate=batch[0], low=lo, high=hi, comparator=strongest if name=='over_best' else ''))
    save(months,out,'by_month')
    return save(summaries,out,'intervals')


if __name__ == '__main__':
    assert __debug__
    locked, observed, out = map(Path,sys.argv[1:])
    a, o = load(locked,observed)
    report = paired(a,sides(a),o,out)
    print(report[(report.period=='primary') & (report.lag==2)].to_string(index=False))
