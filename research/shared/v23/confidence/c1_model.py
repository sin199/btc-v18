"""C1 research. Model inputs stop at T. Only fitting consumes past target labels."""
from pathlib import Path
import os
import sys
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[k] = "1"
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
V23 = HERE.parent
sys.path[:0] = [str(V23 / p) for p in ("d6", "forward", "supervised")]
import model as d1
import train_d6 as d6
import local as l1
from core import D, STEP, HISTORY, H, SYMBOL, END, CAL, EPS, COLS, save, digest, validate

VERSION = "V23-C1"
HORIZONS = d1.HORIZONS
QUANTILES = (.50, .80, .90, .98)
WINDOWS = (1, 3, 6, 12, 24, 48, 96, 288)
METHODS = ("distance", "path", "response", "blend")
GATES = ("p90", "p90_range", "p98", "p98_range")
DAY = D * STEP


def features(b):
    """Same feature order as confidence.mjs. Odd under log-price reflection."""
    validate(b)
    c, hi, lo = [np.log(b[k]) * 10000 for k in ("close", "high", "low")]
    vol = b.volume
    ret = c.diff()
    ref = ret.pow(2).rolling(D).mean().clip(lower=1).pow(.5)
    daily = vol.rolling(D).mean()
    mid = (hi+lo+2*c) / 4
    base, context = {}, {}
    for n in WINDOWS:
        top, bot = hi.rolling(n).max(), lo.rolling(n).min()
        delta = c.diff(n)
        energy = ret.pow(2).rolling(n).sum().clip(lower=n).pow(.5)
        width = (top-bot).clip(lower=1.)
        loc = (2*c-top-bot) / width
        signed = (delta/energy).clip(-4,4)
        avg = (mid*vol).rolling(n).sum() / vol.rolling(n).sum()
        dist = ((c-avg)/energy).clip(-4,4)
        eff = delta / ret.abs().rolling(n).sum().clip(lower=1.)
        base[f'move{n}'], base[f'loc{n}'] = signed, loc
        base[f'dist{n}'], base[f'eff{n}'] = dist, eff
        if n <= 48:
            intensity = np.log(vol.rolling(n).mean()/daily).clip(-3,3)
            risk = np.log(energy / (np.sqrt(n) * ref)).clip(-3,3)
            context[f'vol{n}'] = signed * intensity
            context[f'risk{n}'] = signed * risk
            context[f'edge{n}'] = loc ** 3
            context[f'stretch{n}'] = dist * dist.abs()
            context[f'flow{n}'] = signed * eff.abs()
            context[f'wick{n}'] = (loc-eff) * intensity
            context[f'impact{n}'] = np.tanh(dist) * (risk-intensity)
    frame = pd.DataFrame({**base, **context}).round(6)
    if not np.isfinite(frame.iloc[D:].values).all():
        raise ValueError("invalid feature window")
    return frame


def weights(x, c, columns):
    """One trailing fit. All prediction labels lie strictly before the next block."""
    idx = np.arange(D, len(c)-H)
    if x.shape != (len(c),len(columns)) or len(idx)<30*D or idx[-1]+H >= len(c):
        raise ValueError("invalid training range")
    z = x[idx]
    y = np.column_stack([np.sign(c[idx+h//5]-c[idx]) for h in HORIZONS])
    target = .5*y + .5*y.mean(axis=1, keepdims=True)
    def solve(size):
        rms = np.maximum((z[:,:size]**2).mean(axis=0)**.5, 1e-8)
        a = z[:,:size]/rms
        w = np.zeros((x.shape[1],3))
        w[:size] = np.linalg.solve(a.T @ a/len(a) + np.eye(size), a.T @ target / len(a))/rms[:,None]
        return w
    def norm(w):
        return w/np.maximum((z @ w).std(axis=0), 1e-8)
    distance = np.zeros((len(columns),3))
    for i, ns in enumerate(((3,6,12),(3,12,24),(6,12,24))):
        for n in ns:
            distance[columns.index(f'dist{n}'), i] = -1/3
    full = solve(len(columns))
    raw = (distance, solve(len(WINDOWS)*4), full, .5*(norm(full)+norm(distance)))
    return {k:np.round(w,12) for k,w in zip(METHODS,raw)}


def fit_all(b, venue):
    x = features(b)
    fitted = weights(x.values, b.close.values, list(x))
    result = {}
    for method, w in fitted.items():
        cuts = np.quantile(abs(x.values[-30*D:] @ w), QUANTILES, axis=0).T
        if not np.isfinite(cuts).all() or np.any(np.diff(cuts,axis=1)<=0) or (cuts<=0).any():
            raise ValueError("invalid score cutoffs")
        result[method] = dict(version=VERSION,venue=venue,symbol=SYMBOL[venue],
            method=method,horizons=list(HORIZONS),features=list(x),
            trained_from=int(b.t.iloc[0]),trained_through=int(b.t.iloc[-1]),
            widths=list(WINDOWS),coef=w.T.tolist(),cuts=cuts.tolist())
    return result


def levels(score, cuts):
    if not np.isfinite(score).all() or np.shape(score)[-1]!=3 or np.shape(cuts)!=(3,4):
        raise ValueError('wrong score shape or undefined score')
    return (np.abs(score)[...,None]>=np.asarray(cuts)).sum(axis=-1)


def entry_masks(score, rank, ranges, clock):
    """11 preceding raw marks block an overlapping plan, even after a cancellation."""
    if np.any(np.diff(clock)!=STEP):
        raise ValueError("invalid candidate clock")
    masks = {}
    for gate in GATES:
        raw = (rank[:,0] >= (4 if gate.startswith("p98") else 3)) & (score[:,0]*score[:,1]>0)
        if gate.endswith("range"):
            raw &= ranges>=15
        past = np.r_[0,np.cumsum(raw)]
        idx = np.arange(len(raw))
        spaced = raw & (idx>=11) & (past[idx] == past[np.maximum(0,idx-11)])
        days = (clock-STEP)//DAY
        counts = pd.Series(spaced).groupby(days).cumsum().values
        masks[gate] = (raw, spaced, spaced & (counts<=3))
    return masks


def g2(b, d1s, d6s, ls, price=None):
    """Vectorised G2 reference at T. Live code calls the original guard.mjs."""
    c = b.close
    rng = ((b.high-b.low)/c).rolling(12).mean().values*10000
    limit = np.clip(np.floor(rng*10+.5)/10,15,45)[:,None]
    proposal = np.sign(ls)
    confirm = (proposal == d1s) | (proposal == np.sign(d6s))
    def adverse(n):
        return proposal * ((c/c.shift(n)-1)*10000).values[:,None] <= -limit+1e-8
    conflict = adverse(1) | (adverse(3)&adverse(12))
    if price is not None:
        conflict |= proposal*((price/c.values-1)*10000)[:,None] <= -limit+1e-8
    return np.where(confirm & ~conflict,proposal,0).astype(np.int8)


def structure(b):
    """At T compute both sides' clipped stops, with no future input."""
    c = b.close
    return {s:(c * (1-s*(s*(1-(b.low.rolling(3).min() if s>0 else
             b.high.rolling(3).max())/c)*10000).clip(15,45)/10000)).values for s in (1,-1)}
