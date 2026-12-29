"""Causal research features. All scores are signed margins, not success rates."""
import os
import sys
from pathlib import Path

for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[key] = '1'
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'forward'))
import model as d1
import numpy as np
import pandas as pd
from core import D, validate

WINDOWS = (1, 3, 6, 12, 24, 48, 96, 288)
HORIZONS = d1.HORIZONS
STEP = d1.STEP
VERSION = 'V23-D5'


def design(b):
    """Odd under price reflection in log space (and high/low swap)."""
    validate(b)
    c, high, low = (np.log(b[k])*1e4 for k in ('close', 'high', 'low'))
    r, v = c.diff(), b.volume
    typical = (2*c + high + low)/4
    daily_vol = v.rolling(D).mean()
    daily_rms = r.pow(2).rolling(D).mean().clip(lower=1)**.5
    basic, other = {}, {}
    for n in WINDOWS:
        vol = v.rolling(n).mean()
        scale = r.pow(2).rolling(n).sum().clip(lower=n)**.5
        move = c.diff(n)
        top, bot = high.rolling(n).max(), low.rolling(n).min()
        mean = (typical*v).rolling(n).mean()/vol
        loc = (2*c-top-bot)/(top-bot).clip(lower=1.)
        pos = (move/scale).clip(-4, 4)
        dist = ((c-mean)/scale).clip(-4, 4)
        basic['move'+str(n)] = pos
        basic['loc'+str(n)] = loc
        basic['dist'+str(n)] = dist
        basic['eff'+str(n)] = move/r.abs().rolling(n).sum().clip(lower=1.)
        if n in (1, 3, 6, 12, 24, 48):
            volume = np.log(vol/daily_vol).clip(-3, 3)
            risk = np.log(scale/(np.sqrt(n)*daily_rms)).clip(-3, 3)
            other['volume'+str(n)] = volume*pos
            other['risk'+str(n)] = risk*pos
            other['edge'+str(n)] = loc**3
            other['stretch'+str(n)] = dist*abs(dist)
            other['shape'+str(n)] = pos*basic['eff'+str(n)].abs()
    x = pd.DataFrame({**basic, **other}).round(6)
    if not np.isfinite(x.iloc[D:].to_numpy()).all():
        raise ValueError('invalid normalized features')
    return x


def signed_price(close, index, minutes):
    """Flat endpoints count as incorrect for both signs."""
    return np.sign(close[index+minutes//5]-close[index]).astype('int8')


def cutoffs(score):
    if score.shape != (30*D, 3) or not np.isfinite(score).all():
        raise ValueError('invalid strength window')
    return np.quantile(np.abs(score), .80, axis=0)


def labels(close, begin, stop):
    idx = np.arange(begin+D, stop-max(HORIZONS)//5)
    if not len(idx) or idx[-1]+12 >= stop:
        raise ValueError('labels cross fit boundary')
    return idx, np.column_stack([signed_price(close, idx, h) for h in HORIZONS])


def coefficients(x, y, penalty):
    # No intercept. One shared target plus one head per horizon, both linear.
    rms = np.maximum(np.sqrt((x**2).mean(axis=0)), 1e-8)
    z = x / rms
    gram = z.T @ z / len(z)
    weight = np.linalg.solve(gram + penalty*np.eye(z.shape[1]), z.T @ y / len(z))
    return (.5*weight + .5*weight.mean(axis=1, keepdims=True))/rms[:, None]


def sides(score):
    if not np.isfinite(score).all():
        raise ValueError('invalid score')
    return np.where(score > 0, 1, -1).astype('int8')
