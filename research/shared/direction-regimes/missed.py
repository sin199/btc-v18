"""Market-opportunity recall, including unavailable data, off-clock waves and rejected alerts."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from inputs import PACK
from market import MIN
from score import LAGS, KEYS, BLOCKS, SIDES, load, sides, save

REASONS = ['off_clock','perp','history','active','spot','both','coin','stale',
           'zero','too_few','weak','cooldown','opposite','aligned']


def link(grid, wave, d):
    # There is room for at most one half-hour grid point in [touch-30-d,touch-5-d].
    t = wave.touch.to_numpy()
    candidate = ((t//MIN-5-d)//30)*(MIN*30)
    overlap = t-candidate <= (30+d)*MIN
    candidates = np.where(overlap,candidate,-1)
    tags = grid.status.reindex(candidates,fill_value='stale').values.copy()
    tags[~overlap] = 'off_clock'
    return candidates,tags


def recall(a, grid, observed, out):
    all_calls = a.set_index('t')
    rows, cross, yearly, evidence = [], [], [], []
    for period,(lo,hi) in BLOCKS.items():
        w = pd.read_csv(observed/(period+'_waves.csv.gz'))
        assert (np.diff(w.touch)>=60*MIN).all()
        wave_side = w.side.values
        labels = pd.to_datetime(w.touch,unit='ms',utc=True).dt.strftime('%Y-%m').values
        calendar = pd.period_range(pd.to_datetime(lo,unit='ms'), pd.to_datetime(hi-1,unit='ms'),
                                   freq='M').astype(str)
        for d in LAGS:
            t, status = link(grid,w,d)
            outside = (t!=-1)&((t<lo)|(t>=hi))
            status[outside] = 'stale'
            aligned = all_calls.reindex(t).fillna(0).astype('int64')
            assert np.array_equal((aligned.i.values>0)&~outside,np.isin(status,['ready','coin']))
            f = sides(aligned)
            compact = pd.DataFrame(dict(touch=w.touch, lag=d, candidate=t, market=wave_side))
            for key in KEYS:
                use = (status=='ready')|((status=='coin')&(key in ('N','V')))
                prefix = 'R' if key=='rare' else key
                x = f[key]
                act = aligned[key+'_act'].values
                why = np.select([~use, x==0, aligned[prefix+'_n'].values<80,
                                 act==0, act==-1, x!=wave_side],
                                [status,'zero','too_few','weak','cooldown','opposite'],default='aligned')
                assert np.isin(why, REASONS).all()
                compact[key] = why
                # Independent alert-centric cross-check. Different time search and order of iteration.
                emit = (a[key+'_act']==1)&(a.t>=lo)&(a.t<hi)
                arrived = a.t.values[emit]+d*MIN
                loc = np.searchsorted(w.touch,arrived+5*MIN)
                loc = np.minimum(loc,len(w)-1)
                valid = (w.touch.values[loc]>=arrived+5*MIN)&(w.touch.values[loc]<=arrived+30*MIN)
                hits = loc[valid]
                np.testing.assert_array_equal(hits,np.flatnonzero(np.isin(why,['aligned','opposite'])))
                np.testing.assert_array_equal(why[hits]=='aligned',
                          wave_side[hits]==np.sign(a[prefix].values[emit])[valid])
                for sign,side in SIDES.items():
                    part = wave_side==sign if sign else np.ones(len(w),bool)
                    n = int(part.sum())
                    result = {reason:int(((why==reason)&part).sum()) for reason in REASONS}
                    assert sum(result.values())==n
                    rows.append(dict(period=period,key=key,lag=d,side=side,n=n,
                                     potential=int((use&part).sum()),
                                     potential_correct=int((use&part&(x==wave_side)).sum()),
                                     unalerted=n-result['aligned']-result['opposite'],**result))
                    counts = pd.crosstab(labels[part],why[part]).reindex(index=calendar,
                                         columns=['aligned','opposite'],fill_value=0)
                    size = pd.Series(labels[part]).value_counts().reindex(calendar,fill_value=0)
                    yearly.extend([dict(month=m,key=key,lag=d,side=side,n=int(size.loc[m]),
                               correct=int(counts.loc[m,'aligned']),opposite=int(counts.loc[m,'opposite']))
                               for m in calendar])
            for k1,k2 in [('R','G'),('R','A'),('A','V'),('V','N'),('R','rare')]:
                for name in ['aligned','opposite']:
                    same = (compact[k1]==name)&(compact[k2]==name)
                    lost = (compact[k1]==name)&(compact[k2]!=name)
                    new = (compact[k1]!=name)&(compact[k2]==name)
                    cross.append(dict(period=period, lag=d, old=k1, new=k2, state=name,
                              kept=int(same.sum()), lost=int(lost.sum()), added=int(new.sum()),
                              coin_gap=int((new&(status=='coin')).sum())))
            evidence.append(compact)
    save(rows,out,'recall')
    save(yearly,out,'recall_month')
    save(cross,out,'wave_transitions')
    pd.concat(evidence,ignore_index=True).to_csv(out/'per_wave.csv.gz',index=False,compression=PACK)


if __name__ == '__main__':
    assert __debug__
    locked,observed,calendar,out = map(Path,sys.argv[1:])
    a,_ = load(locked,observed)
    grid = pd.read_csv(calendar).set_index('t')
    recall(a,grid,observed,out)
