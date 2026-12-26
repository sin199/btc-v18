"""No evaluation prices. Every new quarter rescales its own past 120 days."""
from bisect import bisect_left, insort
from collections import defaultdict, deque
import gzip
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.special import expit
from fit import BOUNDARIES, source, design
from inputs import FULL, CORE, DAY, EARLY, PACK
from market import MIN

KEYS = ['R','G','A','U','J','rare','V','N']


def margin(f, model, key):
    table = np.array(model['coef'][key])
    x = design(f, FULL if key in ('R','J','G') else CORE, model['scale'])
    group = (f.t//DAY % 3 if key=='J' else f.state).values
    if len(table) == 1:
        group = np.zeros(len(f), dtype=int)
    pred = np.empty((len(f), 2))
    for j, params in enumerate(table):
        mask = group == j
        pred[mask] = expit(x[mask] @ params[:,1:].T + params[:,0])
    assert np.isfinite(pred).all()
    return np.rint((pred[:,0]-pred[:,1])*100_000_000).astype(np.int64)


def ranks(times, groups, ability):
    """Reference includes prior rejections. T-120 days is included, T excluded."""
    assert len(times) == len(groups) == len(ability) and (np.diff(times)>0).all()
    cells = defaultdict(lambda:(deque(),[]))
    n, ge = np.zeros((2, len(times)), dtype='int32')
    for i, (time, group, signed) in enumerate(zip(times, groups, ability)):
        if signed == 0:
            continue
        queue, ordered = cells[group, signed>0]
        while queue and queue[0][0] < time - 120*DAY:
            removed = queue.popleft()[1]
            assert ordered.pop(bisect_left(ordered, removed)) == removed
        v = abs(signed)
        n[i] = len(queue)
        ge[i] = len(queue)-bisect_left(ordered, v)
        insort(ordered, v)
        queue.append((time, v))
    return n, ge


def act(times, scores, n, ge, limit):
    passed = (scores != 0) & (n >= 80) & (ge < limit)
    result = np.zeros(len(times), dtype='int8')
    free = -1
    for i in np.flatnonzero(passed):
        if times[i] >= free:
            result[i] = 1
            free = times[i]+60*MIN
        else:
            result[i] = -1
    return result


def make(f, models, more):
    pieces = []
    for b, end in zip(BOUNDARIES[:-1], BOUNDARIES[1:]):
        block = f[(f.t >= b - 120*DAY) & (f.t < end)]
        q = block[['t','i','state']].copy()
        q['s15'] = np.sign(block.r15).astype(int)
        q['s240'] = np.sign(block.r240).astype(int)
        for key in (['V','N'] if more else ['R','G','A','U','J']):
            weights = models[str(b)]['extended' if key=='N' else 'common']
            score = margin(block, weights, 'A' if key=='V' else key)
            q[key] = score
            q[key+'_n'], q[key+'_ge'] = ranks(block.t.values, block.state.values, score)
        pieces.append(q[q.t >= b])
    frame = pd.concat(pieces, ignore_index=True)
    np.testing.assert_array_equal(frame.t, f.loc[f.t>=EARLY,'t'])
    for method in (KEYS[-2:] if more else KEYS[:-2]):
        key = 'R' if method=='rare' else method
        frame[method+'_act'] = act(frame.t.values, frame[key].values, frame[key+'_n'].values,
                                   frame[key+'_ge'].values, 5 if method=='rare' else 20)
    return frame


def run(derived, fitted, out):
    assert __debug__
    models = json.loads(gzip.decompress((fitted/'weights.json.gz').read_bytes()))
    shared = make(source(derived,'feature.digest'), models, False)
    both = make(source(derived,'extended.digest'), models, True)
    join = ['t','i','state','s15','s240']
    data = both.merge(shared, on=join, how='left', validate='1:1')
    data['common'] = data.R.notna().astype(int)
    sub = data[data.common == 1]
    assert len(sub) == len(shared) and (sub.A == sub.V).all()
    calls = data.fillna(0).astype(np.int64)
    out.mkdir(exist_ok=False)
    calls.to_csv(out/'calls.csv.gz', index=False, compression=PACK)
    assert calls.t.is_monotonic_increasing
    for name in KEYS:
        take = calls[name+'_act'] == 1
        assert (np.diff(calls.t[take]) >= 60*MIN).all()
        print(name, int(take.sum()), 'released |', (calls[name+'_act']==-1).sum(), 'blocked')


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
