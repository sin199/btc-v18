"""Rolling directional models. Only matured pre-gap labels are available to each fit."""
import gzip
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from market import ROOT, START, STOP, MIN, read, sha
from inputs import CORE, FULL, DAY, EARLY, cents

BOUNDARIES = [int(i.value//1_000_000) for i in pd.date_range('2022-12-01', periods=17,
              freq=pd.offsets.MonthBegin(n=3), tz='UTC')]
assert BOUNDARIES[0] == EARLY and BOUNDARIES[-1] == STOP


def source(derived, name):
    pin, file = (ROOT/name).read_text().split()
    path = derived/file
    assert sha(path.read_bytes()) == pin
    f = pd.read_csv(path, float_precision='round_trip')
    assert f.t.is_monotonic_increasing and f.t.is_unique and (f.t == START + f.i*MIN).all()
    assert f.state.isin([0, 1, 2]).all()
    return f


def target(f, start, p):
    """Exclusive left edge of purge is also the exclusive right edge of label access."""
    cutoff = start - 121*DAY
    assert p[-1, 0] == cutoff-MIN
    sub = f.loc[(f.t >= start-661*DAY) & (f.t+35*MIN < cutoff)]
    k = sub.i.to_numpy()
    loc = k[:, None] + np.array([2, 32, 5, 35])
    assert len(k) and np.max(loc) < len(p) and (p[k, 0] == sub.t).all()
    ok = (p[loc, 5] > 0).all(1)
    col = cents(p[loc[ok], 1])
    change = np.sign(col[:, [1, 3]] - col[:, [0, 2]])
    labels = np.column_stack([(change == s).all(1) for s in [1, -1]]).astype('int64')
    assert np.all(labels.sum(1) <= 1)
    return sub.loc[ok], labels, int((~ok).sum())


def scaling(x):
    low, high = np.quantile(x, [.005, .995], axis=0)
    clipped = x.clip(low, high)
    sd = clipped.std(0)
    sd[high == low] = 1.
    assert np.all(sd > 0)
    return [v.tolist() for v in (low, high, clipped.mean(0), sd)]


def design(f, cols, scale):
    bottom, top, mean, sd = np.array(scale)[:, :len(cols)]
    real = (f[cols].to_numpy().clip(bottom, top) - mean)/sd
    return np.column_stack([real, f.state == 2, f.state == 1])


def solve(x, y):
    rows = []
    for v in y.T:
        model = LogisticRegression(C=.01, solver='lbfgs', tol=1e-10, max_iter=1200)
        model.fit(x, v)
        assert model.n_iter_[0] < 1200 and model.classes_.tolist() == [0, 1]
        rows.append(np.r_[model.intercept_, model.coef_[0]].tolist())
    return rows


def estimate(table, b, p, extra):
    f, y, dropped = target(table, b, p)
    scale = scaling(f[CORE if extra else FULL].values)
    coef, counts = {}, []
    # K is used only as the full-sample fallback of N.
    for cols, shared, stratified in ([(CORE, 'K', ['N'])] if extra else
                                     [(FULL, 'G', ['R', 'J']), (CORE, 'U', ['A'])]):
        x = design(f, cols, scale)
        for key in [shared] + stratified:
            group = (f.t//DAY % 3 if key=='J' else f.state).values
            coef[key] = []
            for j in range(1 if key==shared else 3):
                take = np.ones(len(f), bool) if key==shared else group == j
                pos = y[take].sum(axis=0)
                fallback = take.sum() < 80 or pos.min() == 0 or pos.max() == take.sum()
                if fallback:
                    assert key != shared
                    weights = coef[shared][0]
                else:
                    weights = solve(x[take], y[take])
                coef[key].append(weights)
                counts.append(dict(start=b, method=key, group=j, n=int(take.sum()), up=int(pos[0]),
                                   down=int(pos[1]), fallback=int(fallback)))
    record = np.column_stack([f.t, y]).astype('<i8')
    meta = dict(start=b, universe='extended' if extra else 'common', from_inclusive=b-661*DAY,
                cutoff=b-121*DAY, first=int(f.t.iloc[0]), last=int(f.t.iloc[-1]),
                last_outcome=int(f.t.iloc[-1])+35*MIN, unusable=dropped, n=len(f),
                labels_sha256=sha(record.tobytes()))
    return dict(scale=scale, coef=coef), counts, meta


def run(cache, derived, out):
    assert __debug__
    common = source(derived, 'feature.digest')
    extra = source(derived, 'extended.digest')
    out.mkdir(exist_ok=False)
    models, fits, samples = {}, [], []
    for b in BOUNDARIES[:-1]:
        p = read(cache, 'perp', until=b-121*DAY)
        models[str(b)] = {}
        for f, more in [(common, False), (extra, True)]:
            weights, info, record = estimate(f, b, p, more)
            models[str(b)][record['universe']] = weights
            fits.extend(info)
            samples.append(record)
        del p
    contents = json.dumps(models, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()
    (out/'weights.json.gz').write_bytes(gzip.compress(contents, mtime=0))
    pd.DataFrame(samples).to_csv(out/'training.csv', index=False)
    data = pd.DataFrame(fits)
    data.to_csv(out/'groups.csv', index=False)
    print(data.groupby('method').agg({'n':['min', 'max'], 'fallback':'sum'}))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
