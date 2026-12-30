"""V23-D6. Symmetric, causal ridge direction scores. No evaluation or live data."""
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'supervised'))
from core import END, HISTORY, START, STEP, SYMBOL, archive, digest, save, validate

VERSION = 'V23-D6'
HORIZONS = (30, 45, 60)
CUTOFF = START + END * STEP
WINDOWS = (3, 6, 12, 36, 72)
NAMES = [f'{name}{n}' for n in WINDOWS
         for name in ('z', 'eff', 'loc', 'z_eff', 'z_abs', 'z_vol')] + ['body', 'hour']
RIDGE = 0.1
QUANTILE = 0.60
SCALE = 1_000_000
LIMIT = (2**53 - 1) // HISTORY


def ratio(a, b):
    """Use zero on a flat range or motionless path."""
    return a.div(b.where(b != 0)).where(b != 0, 0.)


def features(bars):
    """[n, 32] odd features, including the trailing hour's sign. First 288 rows NaN."""
    b = bars.reset_index(drop=True)
    validate(b)
    # Integer units keep 288-bar rolling sums exact in both Python and JS.
    u = np.rint(b[['open', 'high', 'low', 'close', 'volume']] * SCALE)
    if (u < 1).any().any() or (u > LIMIT).any().any():
        raise ValueError('bar value outside D6 precision range')
    c, v = u.close, u.volume
    step = c.diff().abs()
    path = step.rolling(HISTORY).sum() / HISTORY
    volume = v.rolling(HISTORY).sum() / HISTORY
    x = []
    for n in WINDOWS:
        move = c.diff(n)
        z = ratio(move, path * np.sqrt(n)).clip(-4, 4)
        eff = ratio(move, step.rolling(n).sum())
        high, low = u.high.rolling(n).max(), u.low.rolling(n).min()
        loc = ratio(2*c - high - low, high - low)
        q = ((v.rolling(n).sum() / n) / volume).clip(0, 4) - 1
        x.extend([z, eff, loc, z * eff.abs(), z * z.abs(), z * q])
    x.extend([ratio(c - u.open, u.high - u.low), np.sign(c.diff(12))])
    result = np.round(np.column_stack(x), 8)
    result[:HISTORY] = np.nan
    if not np.isfinite(result[HISTORY:]).all():
        raise ValueError('invalid features')
    return result


def targets(close, minutes):
    """Final usable row depends on horizon. Ties carry no training direction."""
    if minutes not in HORIZONS:
        raise ValueError('unsupported horizon')
    h = minutes // 5
    i = np.arange(HISTORY, len(close) - h)
    y = np.sign(close[i+h] - close[i])
    keep = y != 0
    return i[keep], y[keep]


def _scores(x, coef):
    # Same left-to-right sum as in the browser.
    out = np.zeros((len(x), len(coef)))
    for j in range(x.shape[1]):
        out += x[:, j, None] * coef[:, j]
    return out


def fit(bars, venue):
    """Fit each horizon on labels wholly contained in the supplied training span."""
    if venue not in SYMBOL or len(bars) <= HISTORY + max(HORIZONS)//5:
        raise ValueError('invalid venue or insufficient training data')
    if bars.t.iloc[0] < START + STEP or bars.t.iloc[-1] > CUTOFF:
        raise ValueError('training exceeds frozen archive bounds')
    x = features(bars)
    model = dict(version=VERSION, venue=venue, symbol=SYMBOL[venue],
                 trained_from=int(bars.t.iloc[0]), trained_through=int(bars.t.iloc[-1]),
                 horizons=list(HORIZONS), features=NAMES.copy(),
                 ridge=RIDGE, quantile=QUANTILE, rows=[], coef=[], cuts=[])
    for h in HORIZONS:
        idx, y = targets(bars.close.to_numpy(), h)
        if not len(idx):
            raise ValueError('no non-flat training targets')
        a = x[idx]
        # RMS only. Subtracting a mean would introduce a directional intercept.
        rms = np.sqrt(np.mean(a*a, axis=0))
        rms[rms == 0] = 1.
        z = a / rms
        gram = z.T @ z / len(idx) + RIDGE * np.eye(z.shape[1])
        coef = np.linalg.solve(gram, z.T @ y / len(idx)) / rms
        coef = np.round(coef, 12)
        cut = float(np.quantile(np.abs(_scores(a, coef[None, :])), QUANTILE))
        if not np.isfinite(cut) or cut <= 0:
            raise ValueError('invalid training threshold')
        model['rows'].append(len(idx))
        model['coef'].append(coef.tolist())
        model['cuts'].append(cut)
    return model


def predict(bars, model):
    """[n,3] signed scores. Positive = up, negative = down, zero = neutral."""
    if (model['version'] != VERSION or model['venue'] not in SYMBOL
            or model['symbol'] != SYMBOL[model['venue']]
            or model['horizons'] != list(HORIZONS) or model['features'] != NAMES):
        raise ValueError('incompatible model')
    coef = np.asarray(model['coef'], dtype=float)
    if coef.shape != (len(HORIZONS), len(NAMES)) or not np.isfinite(coef).all():
        raise ValueError('invalid coefficients')
    return _scores(features(bars), coef)


def load(venue, folder=HERE/'weights'):
    if venue not in SYMBOL:
        raise ValueError('invalid venue')
    path = folder / f'{venue}.json'
    lock = json.loads((folder/'lock.json').read_text())
    if digest(path) != lock[path.name]:
        raise ValueError('frozen weights changed')
    m = json.loads(path.read_text())
    if m['venue'] != venue or m['trained_through'] != CUTOFF:
        raise ValueError('wrong venue or training cutoff')
    return m


def train(folder):
    folder.mkdir(parents=True, exist_ok=False)
    lock = {}
    for venue in SYMBOL:
        model = fit(archive(venue, END), venue)
        path = folder / f'{venue}.json'
        save(path, model)
        lock[path.name] = digest(path)
        print(venue, model['rows'], model['cuts'], lock[path.name], flush=True)
    save(folder/'lock.json', lock)


if __name__ == '__main__':
    train(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE/'weights')
