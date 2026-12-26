"""Lock A/B/N on raw pre-delivery UM records. No test outcome is an input."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from spot.source import GAP, TEST, pinned, require
from spot.train import PRICE, classify, gate, labels_at, ratio, ret
from spot.prints.collect import windows

MORE = ['count_gap60', 'count_gap30']


def summarize(base, x):
    require(x.shape == (len(base), 90, 14), 'expected an exact pre-alert window')
    first, last = x[:, :60], x[:, 60:]
    raw = base[['t', 'G', 'previous']].copy()
    raw['jumps'] = x[:, :, 13].sum(axis=1)
    ok = raw.jumps.eq(0).to_numpy()
    for tag, segment in [('60', first), ('30', last)]:
        active = segment[:, :, 7] > 0
        ok &= active.any(axis=1)
        pos = segment.shape[1] - 1 - active[:, ::-1].argmax(axis=1)
        raw['last'+tag] = segment[np.arange(len(base)), pos, 4]
        raw['buy'+tag] = segment[:, :, 5].sum(axis=1)
        raw['sell'+tag] = segment[:, :, 6].sum(axis=1)
        raw['nb'+tag] = segment[:, :, 8].sum(axis=1)
        raw['ns'+tag] = segment[:, :, 7].sum(axis=1) - raw['nb'+tag]
        require(((raw['nb'+tag] > 0) == (raw['buy'+tag] > 0)).all(), 'buy mismatch')
        require(((raw['ns'+tag] > 0) == (raw['sell'+tag] > 0)).all(), 'sell mismatch')
    raw['usable'] = ok.astype(int)
    return raw


def design(f):
    x = pd.DataFrame(dict(margin=f.G*1.e-8, side=np.sign(f.G),
                          um90=ret(f.last30, f.previous), um30=ret(f.last30, f.last60)))
    for tag in ('60', '30'):
        x['flow'+tag] = ratio(f['buy'+tag], f['sell'+tag])
        x['count_gap'+tag] = ratio(f['nb'+tag], f['ns'+tag]) - x['flow'+tag]
    x.loc[f.usable != 1] = np.nan
    for c in MORE:
        x['old_'+c] = x[c].shift(1)
    return x


def fit(raw, train):
    y = labels_at(raw.t, train, (150, 330, 1950, 2130))
    z = design(raw)
    answer = raw[['t', 'G', 'usable']].copy()
    models = {}
    for k, cols in [('A', PRICE), ('B', PRICE+MORE), ('N', PRICE+['old_'+c for c in MORE])]:
        answer[k], models[k] = classify(z[cols], y, raw.t < GAP)
        answer[[k+'_n', k+'_le', k+'_keep']] = gate(raw.t, answer[k])
        require((answer.loc[raw.usable == 0, k] == 0).all(), k)
    answer['trend_raw'] = np.where(raw.usable == 1, np.sign(raw.last30-raw.previous), 0)
    answer['fade_raw'] = -answer.trend_raw
    return answer.loc[raw.t >= TEST].reset_index(drop=True), models


def run(cache, manifest, out):
    t, x = windows(cache, manifest, 'perp', 90)
    base = pd.read_csv(pinned('tape/locked/inputs.csv'))
    train = pd.read_csv(pinned('tape/locked/train.csv'))
    require(t == base.t.tolist(), 'wrong population')
    raw = summarize(base, x)
    decisions, models = fit(raw, train)
    require(len(decisions) == 665, 'test clock')
    checks = []
    for m in pd.date_range('2024-12-01', periods=24, freq='MS', tz='UTC'):
        start = m.value//10**6
        alt = raw.copy()
        alt.loc[alt.t >= start, 'usable'] = 0
        redo, params = fit(alt, train)
        mask = decisions.t < start
        require(params == models and redo[mask].equals(decisions[mask]), 'lookahead')
        checks.append(dict(month=m.strftime('%Y-%m'), earlier=int(mask.sum())))
    report = dict(cutoffs=checks, windows=980, records=int(x[:, :, 7].sum()),
                  inputs_bytes_sha256=sha256(x.tobytes()).hexdigest(),
                  any_jump=int(raw.jumps.gt(0).sum()), usable=int(raw.usable.sum()),
                  has_clock=int(decisions.usable.sum()), valid_train={k: v['n'] for k, v in models.items()})
    out.mkdir()
    raw.to_csv(out/'inputs.csv', index=False)
    decisions.to_csv(out/'decisions.csv', index=False)
    for k, v in [('guard', report), ('coef', models)]:
        (out/(k+'.json')).write_text(json.dumps(v, sort_keys=True, indent=2, allow_nan=False)+'\n')
    print('valid training', report['valid_train'], 'test with no jumps', report['has_clock'],
          'B kept', int(decisions.B_keep.sum()))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
