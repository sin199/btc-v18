"""V23-L1: three signed ridge scores using only the last hour and its start close."""
import json
from pathlib import Path
import sys

import numpy as np

from train_d6 import (CUTOFF, END, HISTORY, HORIZONS, LIMIT, RIDGE, SCALE, START, STEP,
                      SYMBOL, _scores, archive, digest, ratio, save, targets)

HERE = Path(__file__).resolve().parent
VERSION = 'V23-L1'
WINDOWS = (1, 2, 3, 6, 9, 12)
HOUR = 12
NAMES = [f'{name}{n}' for n in WINDOWS for name in ('eff', 'loc', 'move', 'vol')] + ['body']


def features(bars):
    """Use only 13 consecutive close timestamps. No older values enter a row."""
    b = bars.reset_index(drop=True)
    vals = b[['open', 'high', 'low', 'close', 'volume']]
    if (len(b) < HOUR+1 or not np.isfinite(b.t).all() or b.t.iloc[0] % STEP
            or not b.t.diff().iloc[1:].eq(STEP).all() or not np.isfinite(vals).all().all()
            or (b.low > np.minimum(b.open, b.close)).any()
            or (b.high < np.maximum(b.open, b.close)).any()):
        raise ValueError('invalid or non-contiguous L1 bars')
    u = np.rint(vals * SCALE)
    if (u < 1).any().any() or (u > LIMIT).any().any():
        raise ValueError('value outside L1 precision range')
    c, v = u.close, u.volume
    step = c.diff().abs()
    path = step.rolling(HOUR).sum()
    avg = v.rolling(HOUR).sum() / HOUR
    x = []
    for n in WINDOWS:
        delta = c.diff(n)
        high, low = u.high.rolling(n).max(), u.low.rolling(n).min()
        eff = ratio(delta, step.rolling(n).sum())
        loc = ratio(2*c - high - low, high - low)
        move = ratio(delta, path)
        rel = ((v.rolling(n).sum()/n) / avg).clip(0, 4)
        x.extend([eff, loc, move, move * rel])
    x.append(ratio(c - u.open, u.high - u.low))
    out = np.round(np.column_stack(x), 8)
    out[:HOUR] = np.nan
    if not np.isfinite(out[HOUR:]).all():
        raise ValueError('invalid local features')
    return out


def fit(bars, venue):
    """Same training rows as D6, even though inference needs only 13 bars."""
    if venue not in SYMBOL or len(bars) <= HISTORY + max(HORIZONS)//5:
        raise ValueError('invalid venue or insufficient training data')
    if bars.t.iloc[0] < START + STEP or bars.t.iloc[-1] > CUTOFF:
        raise ValueError('outside training archive')
    x = features(bars)
    model = dict(version=VERSION, venue=venue, symbol=SYMBOL[venue],
                 trained_from=int(bars.t.iloc[0]), trained_through=int(bars.t.iloc[-1]),
                 horizons=list(HORIZONS), features=NAMES.copy(), ridge=RIDGE, rows=[], coef=[])
    for h in HORIZONS:
        idx, y = targets(bars.close.to_numpy(), h)
        if not len(idx):
            raise ValueError('no non-flat training targets')
        a = x[idx]
        rms = np.sqrt(np.mean(a*a, axis=0))
        rms[rms == 0] = 1.
        z = a / rms
        gram = z.T @ z / len(idx) + RIDGE * np.eye(z.shape[1])
        coef = np.linalg.solve(gram, z.T @ y / len(idx)) / rms
        model['rows'].append(len(idx))
        model['coef'].append(np.round(coef, 12).tolist())
    return model


def predict(bars, model):
    """[n,3] signed up scores. The first 12 rows lack a complete hour."""
    if (model['version'] != VERSION or model['venue'] not in SYMBOL
            or model['symbol'] != SYMBOL[model['venue']]
            or model['horizons'] != list(HORIZONS) or model['features'] != NAMES):
        raise ValueError('incompatible local model')
    coef = np.asarray(model['coef'], dtype=float)
    if coef.shape != (len(HORIZONS), len(NAMES)) or not np.isfinite(coef).all():
        raise ValueError('invalid local weights')
    return _scores(features(bars), coef)


def load(venue, folder=HERE/'local_weights'):
    if venue not in SYMBOL:
        raise ValueError('invalid venue')
    path = folder / f'{venue}.json'
    lock = json.loads((folder/'lock.json').read_text())
    if digest(path) != lock[path.name]:
        raise ValueError('frozen L1 weights changed')
    m = json.loads(path.read_text())
    if m['venue'] != venue or m['trained_through'] != CUTOFF or m['version'] != VERSION:
        raise ValueError('wrong L1 release')
    return m


def train(folder):
    folder.mkdir(parents=True, exist_ok=False)
    lock = {}
    for venue in SYMBOL:
        model = fit(archive(venue, END), venue)
        path = folder / f'{venue}.json'
        save(path, model)
        lock[path.name] = digest(path)
        print(venue, model['rows'], lock[path.name], flush=True)
    save(folder/'lock.json', lock)


if __name__ == '__main__':
    train(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE/'local_weights')
