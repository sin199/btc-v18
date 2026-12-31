"""V23-D7: causal eight-hour relative pricing, two starting clocks. OKX simulation only."""
import os
for _key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
    os.environ[_key] = '1'

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
STEP = 300_000
WARMUP = 96
BAR_COUNT = 365 * 288
START = 1765843200000
END = START + STEP * BAR_COUNT
WINDOWS = [1, 3, 6, 12, 36]
HORIZONS = [30, 45, 60]
DELAYS = [0, 5]
ALPHA = .2
HALF_LIFE = 120 * 288
QUANTILE = .60
COLS = ['t', 'open', 'high', 'low', 'close', 'volume', 'turnover', 'index_px', 'mark_px']
NAMES = [f'{key}_{w}' for w in WINDOWS for key in (
    'move', 'eff', 'loc', 'vs_vwap', 'vwap_loc', 'basis', 'premium',
    'impulse', 'volume_move', 'volume_basis', 'volume_premium')]
NAMES += ['reprice', 'index_move', 'wick']


def archive(path):
    a = np.fromfile(path, '<f8').reshape(BAR_COUNT, len(COLS))
    if not np.array_equal(a[:, 0], START + STEP*np.arange(BAR_COUNT)):
        raise ValueError('archive time')
    b = pd.DataFrame(a, columns=COLS)
    b.t = b.t.astype('int64') + STEP
    validate(b)
    return b


def validate(b):
    if (len(b) <= WARMUP or not b.index.equals(pd.RangeIndex(len(b))) or
        not np.isfinite(b[COLS]).all().all() or (b[COLS] <= 0).any().any() or
        (b.t % STEP != 0).any() or (b.t.diff()[1:] != STEP).any() or
        (b.low > b[['open', 'close']].min(axis=1)).any() or
        (b.high < b[['open', 'close']].max(axis=1)).any() or
        (b.turnover / b.volume < b.low-.01).any() or
        (b.turnover / b.volume > b.high+.01).any()):
        raise ValueError('invalid aligned OKX input')


def ratio(a, b):
    return (a / b.where(b != 0)).where(b != 0, 0.)


def features(b):
    validate(b)
    c, v = b.close, b.volume
    path = c.diff().abs()
    unit = np.maximum(path.rolling(WARMUP).mean(), c / 10000.)
    avg = v.rolling(WARMUP).mean()
    basis = 10000*(c-b.index_px)/b.index_px
    centre = basis.rolling(WARMUP).mean()
    premium = 10000*(c-b.mark_px)/b.mark_px
    columns = []
    for w in WINDOWS:
        delta = c.diff(w)
        scale = unit * np.sqrt(w)
        move = (delta / scale).clip(-4., 4.)
        eff = ratio(delta, path.rolling(w).sum())
        hi, lo = b.high.rolling(w).max(), b.low.rolling(w).min()
        vwap = b.turnover.rolling(w).sum() / v.rolling(w).sum()
        relative = (v.rolling(w).mean() / avg).clip(0., 4.) - 1
        basis_dev = (basis.rolling(w).mean() - centre).clip(-5., 5.)
        gap = premium.rolling(w).mean().clip(-3., 3.)
        columns += [move, eff, ratio(2*c-hi-lo, hi-lo),
                    ((c-vwap)/scale).clip(-4., 4.), ratio(2*vwap-hi-lo, hi-lo).clip(-1., 1.),
                    basis_dev, gap, move * eff.abs(), relative * move,
                    relative * basis_dev, relative * gap]
    columns += [basis.diff().clip(-5., 5.), (b.index_px.diff() / unit).clip(-4., 4.),
                ratio(c+b.open-b.high-b.low, b.high-b.low)]
    x = np.round(np.column_stack(columns), 8)
    x[:WARMUP] = np.nan
    if x.shape[1] != len(NAMES) or not np.isfinite(x[WARMUP:]).all():
        raise ValueError('features')
    return x


def learn(x, close, minutes):
    # Both heads use exactly the same eligible decisions. Every delayed label is mature.
    n = minutes // 5
    eligible = np.arange(WARMUP, len(close)-n-max(DELAYS)//5)
    if minutes not in HORIZONS or not len(eligible):
        raise ValueError('insufficient history')
    y = np.column_stack([np.sign(close[eligible+d//5+n] - close[eligible+d//5])
                         for d in DELAYS])
    w = np.exp2((eligible - eligible[-1]) / HALF_LIFE)
    w /= w.sum()
    a = x[eligible]
    rms = np.sqrt(w @ (a*a))
    rms[rms == 0] = 1.
    z = a / rms
    g = z.T @ (w[:, None] * z) + ALPHA*np.eye(z.shape[1])
    coef = np.round(np.linalg.solve(g, z.T @ (w[:, None] * y)).T / rms, 12)
    scores = a @ coef.T
    cut = round(float(np.quantile(np.abs(scores.mean(axis=1)), QUANTILE)), 12)
    if not np.isfinite(coef).all() or not np.isfinite(cut) or cut <= 0:
        raise ValueError('degenerate model')
    return dict(minutes=minutes, rows=len(eligible), cut=cut, coef=coef.tolist())


def fit(b):
    if len(b) != BAR_COUNT or b.t.iloc[-1] != END or b.t.iloc[0] != START+STEP:
        raise ValueError('wrong training boundary')
    x = features(b)
    return dict(version='V23-D7', venue='okx', symbol='BTC-USDT-SWAP', step=STEP,
                trainedFrom=START+STEP, trainedThrough=END, warmup=WARMUP, windows=WINDOWS,
                features=NAMES, delays=DELAYS, ridge=ALPHA, halfLife=HALF_LIFE, quantile=QUANTILE,
                heads=[learn(x, b.close.to_numpy(), h) for h in HORIZONS])


def train(path):
    model = fit(archive(path))
    model['archiveSha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    return (json.dumps(model, sort_keys=True, allow_nan=False, separators=(',', ':'))+'\n').encode()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=HERE.parents[2]/'okx.bin')
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    data = train(args.data)
    with args.destination.open('xb') as out:
        out.write(data)
    print(hashlib.sha256(data).hexdigest(), args.destination)
