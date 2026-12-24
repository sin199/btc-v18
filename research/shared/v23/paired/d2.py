"""Fixed, direction-symmetric 30/45/60 minute challenger for the paired experiment."""
import json
import os
import sys
from pathlib import Path

for var in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[var] = '1'

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'forward'))
import model as d1
import numpy as np
import pandas as pd
from core import BASE, COLS, validate

VENUE = 'okx'
VERSION = 'V23-D2'
WEIGHTS = HERE / 'okx.json'
EXTRA = ['vwap', 'index_px', 'mark_px']
WINDOWS = (1, 3, 6, 12, 36, 72, 288)


def inputs(b):
    """Only trailing observations. Positive prices are in USDT and volume in BTC."""
    validate(b)
    if (not np.isfinite(b[EXTRA].to_numpy()).all() or (b[EXTRA] <= 0).any().any()
            or (b.vwap < b.low - .01).any() or (b.vwap > b.high + .01).any()):
        raise ValueError('invalid VWAP / index / mark')
    c, h, l, w = (np.log(b[k]) * 1e4 for k in ('close', 'high', 'low', 'vwap'))
    ret, v = c.diff(), b.volume
    f = {}
    for n in WINDOWS:
        path = c - c.shift(n)
        # 1 bp per bar floor avoids exploding ratios on flat paths.
        scale = np.sqrt(ret.pow(2).rolling(n).sum().clip(lower=n))
        top, low = h.rolling(n).max(), l.rolling(n).min()
        avg = (w*v).rolling(n).sum() / v.rolling(n).sum()
        f[f'move{n}'] = (path / scale).clip(-4, 4)
        f[f'eff{n}'] = path / ret.abs().rolling(n).sum().clip(lower=1.)
        f[f'pos{n}'] = (2*c - top - low) / (top - low).clip(lower=1.)
        f[f'wap{n}'] = ((c - avg) / scale).clip(-4, 4)
    for n in (1, 3, 6, 12):
        ratio = np.log(v.rolling(n).mean() / v.rolling(288).mean()).clip(-3, 3)
        f[f'volume_move{n}'] = f[f'move{n}'] * ratio
        f[f'trend_move{n}'] = f[f'move{n}'] * f['eff36'].abs()
    for name in ('index_px', 'mark_px'):
        gap = c - np.log(b[name])*1e4
        scale = gap.rolling(288).std(ddof=0).clip(lower=.1)
        f[f'{name}_dist'] = ((gap - gap.rolling(288).mean()) / scale).clip(-5, 5)
        for n in (1, 3, 12):
            f[f'{name}_change{n}'] = (gap.diff(n) / scale).clip(-5, 5)
    x = pd.DataFrame(f).round(6)
    if not np.isfinite(x.iloc[d1.HISTORY:].to_numpy()).all():
        raise ValueError('non-finite input')
    return x


def training_frame():
    b = d1.archive(VENUE, d1.END)
    raw = np.fromfile(BASE / 'okx.bin', '<f8').reshape(-1, 9)
    if len(raw) != len(b) or b.t.iat[-1] != d1.CUTOFF:
        raise ValueError('training boundary')
    b['vwap'] = raw[:, 6] / raw[:, 5]
    b['index_px'], b['mark_px'] = raw[:, 7], raw[:, 8]
    return b


def train(path):
    from sklearn.linear_model import LogisticRegression

    b = training_frame()
    x = inputs(b)
    heads = []
    for h in d1.HORIZONS:
        idx, y = d1.targets(b.close.to_numpy(), h)
        if idx[-1]+h//5 >= len(b) or idx[0] < d1.HISTORY:
            raise ValueError('unmatured training label')
        design = x.to_numpy()[idx]
        rms = np.sqrt((design**2).mean(axis=0)).clip(min=1e-8)
        z = design/rms
        # With no intercept, mirrored (−z, 1−y) has exactly the same loss.
        fit = LogisticRegression(C=.001, fit_intercept=False, tol=1e-9,
                                 max_iter=1000, solver='lbfgs').fit(z, y)
        if fit.n_iter_.max() >= 1000:
            raise ValueError('fit did not converge')
        coef = fit.coef_[0]/rms
        check = design[::53]
        pred = 1/(1+np.exp(-(check @ coef)))
        np.testing.assert_allclose(pred, fit.predict_proba(check/rms)[:, 1], atol=1e-12, rtol=0)
        heads.append(dict(minutes=h, n=len(idx), last_input=int(b.t.iloc[idx[-1]]),
                          last_label=int(b.t.iloc[idx[-1]+h//5]), coef=coef.tolist()))
        print(h, len(idx), 'matured training observations, export checked', flush=True)
    if path.exists():
        raise FileExistsError(path)
    d1.save(path, dict(version=VERSION, venue=VENUE, symbol=d1.SYMBOL[VENUE],
                       archive=d1.digest(BASE / 'okx.bin'), trained_through=d1.CUTOFF,
                       features=list(x), heads=heads))


def load():
    m = json.loads(WEIGHTS.read_text())
    if (m['version'] != VERSION or m['venue'] != VENUE or m['symbol'] != d1.SYMBOL[VENUE]
            or m['trained_through'] != d1.CUTOFF
            or [head['minutes'] for head in m['heads']] != list(d1.HORIZONS)
            or any(head['last_label'] > d1.CUTOFF for head in m['heads'])):
        raise ValueError('wrong D2 weights')
    return m


def compare(b, baseline, candidate):
    if len(b) != d1.HISTORY + 1:
        raise ValueError('need 289 closed bars')
    first = d1.predict(baseline, b[COLS])
    x = inputs(b)
    if list(x) != candidate['features']:
        raise ValueError('wrong feature order')
    coef = np.array([head['coef'] for head in candidate['heads']])
    p = 1/(1+np.exp(-(coef @ x.to_numpy()[-1])))
    if p.shape != (3,) or not np.isfinite(p).all():
        raise ValueError('invalid scores')
    sides = np.where(p == .5, first['directions'], np.where(p > .5, 1, -1))
    return dict(d1=first, d2=dict(scores=p.tolist(), directions=sides.tolist()))


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: python -B d2.py NEW_OUTPUT.json')
    train(Path(sys.argv[1]))
