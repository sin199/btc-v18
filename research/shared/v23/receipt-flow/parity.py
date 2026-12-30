"""Check the gap-free final block against unmodified upstream V23 functions."""
from pathlib import Path
import sys
import json
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'confidence'))
import walk


def run(folder, out):
    # Independently aggregate from 1m. No RF01 imports or saved first-stage weights.
    a = np.load(folder/'perp.npy', mmap_mode='r')
    start = pd.Timestamp('2021-12-01')
    t = pd.date_range(start, periods=len(a), freq='min')
    b = pd.DataFrame(a[:,:5], index=t, columns=['open','high','low','close','volume'])
    b = b.loc['2025-09-01':]
    assert b.volume.min()>0
    z = b.resample('5min', label='right').agg(dict(open='first',high='max',low='min',
                                                     close='last',volume='sum'))
    z = z / [100,100,100,100,1000]
    z.insert(0,'t',z.index.as_unit('ms').asi8)
    train = z.loc[:'2026-08-31 23:00'].reset_index(drop=True)
    tape = z.loc['2026-08-30 23:05':'2026-11-30 22:55'].reset_index(drop=True)
    weights = walk.fit_all(train,'bn')['response']
    forecast = walk.features(tape).values[walk.D:] @ np.array(weights['coef']).T
    rank = walk.levels(forecast, weights['cuts'])
    base, guarded = walk.g2_base(tape,train,'bn')
    times = tape.t.to_numpy()[walk.D:]
    start_ms = int(pd.Timestamp('2026-09-01',tz='UTC').timestamp()*1000)
    take = (times>=start_ms) & (guarded[:,0]*forecast[:,0]>0) & (rank[:,0]>=3)
    saved = pd.read_csv(out/'candidates.csv', float_precision='round_trip')
    prev = int(saved.t[saved.block<11].max())
    sel = []
    for i in np.flatnonzero(take):
        if times[i] >= prev+3600000:
            prev = times[i]
            sel.append(i)
    expected = saved[saved.block==11]
    np.testing.assert_array_equal(expected.t,times[sel])
    np.testing.assert_array_equal(expected.d1,base[sel,0])
    np.testing.assert_array_equal(expected.side,guarded[sel,0])
    np.testing.assert_allclose(expected.score,forecast[sel,0],atol=1e-9,rtol=0)
    summary = pd.read_csv(out/'folds.csv').iloc[-1]
    assert take.sum() == summary.c1 and (guarded[times>=start_ms,0]!=0).sum()==summary.g2
    print(json.dumps(dict(block=11, eligible=int(take.sum()), spaced=len(sel),
                          max_score_error=float(np.max(abs(expected.score-forecast[sel,0]))))))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('enable assertions')
    run(*map(Path,sys.argv[1:]))
