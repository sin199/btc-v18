"""No evaluation prices. Fit once, then lock decisions, matched history and all exclusions."""
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from market import MIN, ROOT, SPLITS, START, read, sha
from events import DESIGN, ZIP

RULES = ['FA01', 'repeat_only', 'flow_only', 'recover', 'fade', 'pursue']
METHODS = RULES + list(DESIGN)
HOUR = 60*MIN


def cooled(times, allowed):
    chosen = np.zeros(len(times), np.int8)
    free = -1
    for i in np.flatnonzero(allowed):
        if times[i] >= free:
            chosen[i] = 1
            free = times[i]+HOUR
    return chosen


def subsets(frame):
    back = frame.back.eq(1)
    wall, strong = frame.repeat.eq(1), frame.strong.eq(1)
    ok = np.ones(len(frame), bool)
    return {'FA01': back & wall & strong, 'repeat_only': back & wall,
            'flow_only': back & strong, 'recover': back, 'fade': ok, 'pursue': ok}


def pair(frame, treatment):
    assert frame.period.nunique() == 1
    bucket = defaultdict(list)
    taken = set()
    control = np.zeros(len(frame), np.int64)
    for i, r in enumerate(frame.itertuples()):
        key = (r.s, (r.t//HOUR)%24//6, r.range_bin, r.dist_bin)
        if r.back and r.strong and not r.repeat:
            bucket[key].append(r.t)
        if not treatment[i]:
            continue
        for candidate in reversed(bucket[key]):
            dt = r.t-candidate
            if dt > 180*24*HOUR:
                break
            if dt >= HOUR and candidate not in taken:
                control[i] = candidate
                taken.update(range(candidate-HOUR+MIN, candidate+HOUR, MIN))
                break
    assert np.all(np.diff(np.sort(control[control > 0])) >= HOUR)
    return control


def train_labels(p, times):
    assert p[-1, 0] < SPLITS['fit'][1]
    assert times.max()+35*MIN < SPLITS['fit'][1]
    j = (times-START)//MIN
    ix = j[:, None]+np.array([1, 31, 5, 35])
    good = (p[ix, 5] > 0).all(1)
    signs = np.sign(p[ix[:, [1, 3]], 1] - p[ix[:, [0, 2]], 1])
    return good, signs


def classify(frame, price_train):
    fit = frame.period.eq('fit') & frame.common.eq(1)
    useful, y = train_labels(price_train, frame.loc[fit, 't'].to_numpy())
    cal = frame.period.eq('cal') & frame.common.eq(1)
    test = frame.period.eq('test')
    common = frame.common.to_numpy() == 1
    meta = dict(nfit=int(useful.sum()), ncal=int(cal.sum()), last_fit_t=int(frame[fit].t.max()),
                last_cal_t=int(frame[cal].t.max()), first_test_t=int(frame[test].t.min()), models={})
    calls = frame.loc[test, ['t', 's', 'level_cents', 'age', 'other_age', 'range_bin', 'dist_bin',
                       'back', 'hold', 'strong', 'repeat', 'common', 'trend', 'flow']].copy()
    calls['state'] = np.select([calls.back.eq(1), calls.hold.eq(1)], ['back', 'hold'], default='other')
    d = frame[test]
    for key, flag in subsets(d).items():
        calls[key+'_side'] = calls.s if key == 'pursue' else -calls.s
        calls[key+'_ok'] = np.asarray(flag, int)
        calls[key] = cooled(calls.t.to_numpy(), flag)
    calls['control'] = pair(d, calls.FA01.to_numpy())

    for name, design in DESIGN.items():
        x = frame[design].to_numpy('float64').copy(order='C')
        train = x[fit][useful]
        center, scale = train.mean(0), train.std(0)
        scale[scale == 0] = 1.
        z = np.clip((x-center)/scale, -5, 5)
        scores = {}
        section = {'columns': design, 'mean': center.tolist(), 'sd': scale.tolist()}
        for side, label in [(1, 'long'), (-1, 'short')]:
            event = (y[useful] == side).all(1).astype(int)
            model = LogisticRegression(C=.05, solver='lbfgs', tol=1e-9, max_iter=2000)
            model.fit(z[fit][useful], event)
            assert max(model.n_iter_) < 2000
            probs = np.full(len(z), np.nan)
            probs[common] = model.predict_proba(z[common])[:, 1]
            scores[side] = probs
            calls[name+'_'+label] = probs[test]
            section[label] = dict(coef=model.coef_[0].tolist(), intercept=float(model.intercept_[0]),
                                  positives=int(event.sum()), iters=int(model.n_iter_[0]))
        win = np.where(scores[1] > scores[-1], 1, np.where(scores[1] < scores[-1], -1, 0))
        allowed = np.zeros(len(frame), bool)
        for side, label in [(1, 'long'), (-1, 'short')]:
            anchor = (win == side) & cal
            ranks = np.sort(scores[side][anchor])
            cutoff = float(ranks[-84]) if len(ranks) >= 84 else 0.
            section[label].update(cutoff=cutoff, winners=int(len(ranks)),
                                  at_cutoff=int(np.sum(ranks >= cutoff)))
            allowed |= (win == side) & (scores[side] >= cutoff)
        meta['models'][name] = section
        calls[name+'_side'] = win[test]
        calls[name+'_ok'] = allowed[test].astype(int)
        calls[name] = cooled(calls.t.to_numpy(), allowed[test])
    cols = ['t', 's', 'level_cents', 'age', 'other_age', 'range_bin', 'dist_bin', 'back', 'hold',
            'strong', 'repeat', 'common', 'trend', 'flow', 'control']
    for col in cols:
        calls[col] = calls[col].astype('int64')
    return calls.reset_index(drop=True), meta


def run(cache, source, target):
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'], check=True, cwd=ROOT)
    frame = pd.read_csv(source, float_precision='round_trip')
    assert frame.t.is_monotonic_increasing and frame.t.is_unique
    limited = read(cache, 'perp', SPLITS['fit'][1])
    calls, meta = classify(frame, limited)
    target.mkdir(exist_ok=False)
    meta['event_archive_sha256'] = sha(source.read_bytes())
    (target/'models.json').write_text(json.dumps(meta, sort_keys=True, indent=2, allow_nan=False)+'\n')
    calls.to_csv(target/'decisions.csv.gz', index=False, compression=ZIP)
    sizes = frame.assign(n=1).groupby(['period', 's'])[['n','common','back','hold','repeat','strong']].sum()
    sizes.to_csv(target/'population.csv')
    counts = []
    for name in METHODS:
        for side in [0, 1, -1]:
            a = calls if not side else calls[calls[name+'_side'] == side]
            count = (a[name] == 1).sum()
            counts.append(dict(rule=name, side=side, eligible=int(a[name+'_ok'].sum()), issued=count,
                               matched=int((a.control>0).sum()) if name == 'FA01' else None))
    sizes = pd.DataFrame(counts)
    sizes.to_csv(target/'counts.csv', index=False)
    print(sizes[sizes.side == 0].to_string(index=False))


if __name__ == '__main__':
    assert __debug__
    run(*map(Path, sys.argv[1:]))
