"""Venue-local trend and funding states on the UTC eight-hour grid."""
from importlib.util import module_from_spec, spec_from_file_location
from operator import index
from pathlib import Path

import numpy as np
import pandas as pd

_spec = spec_from_file_location("v21_team_regime", Path(__file__).resolve().parents[1]/"v21-team/regime.py")
_regime = module_from_spec(_spec)
_spec.loader.exec_module(_regime)

SLOT = 8*3_600_000
TOL_BP = 1e-10


def states(bars, slots, start, end):
    """One row per T in [start,end). Prices close at T, rates end at T-8h."""
    start, end = index(start), index(end)
    if start>=end or start%SLOT or end%SLOT:
        raise ValueError("Expected increasing UTC eight-hour boundaries in milliseconds")
    t = np.arange(start,end,SLOT,dtype=np.int64)
    if bars.empty:
        raise ValueError("Missing four-hour warmup")
    origin = int(bars.t.iat[0])
    if origin%(3*SLOT) or start-origin<200*_regime.BLOCK*_regime.STEP:
        raise ValueError("Expected UTC midnight origin and 200 completed four-hour bars")
    i = (t-origin)//_regime.STEP-1
    if i[-1]>=len(bars):
        raise ValueError("Missing five-minute prices through last requested close")
    prefix = bars.iloc[:i[-1]+1]
    x = _regime.classify(prefix).loc[i]
    close = prefix.c.to_numpy()[i]
    up = ((close>x.ema20)&(x.ema20>x.ema50)&(x.ema50>x.ema200)&(x.di_plus>x.di_minus))
    down = ((close<x.ema20)&(x.ema20<x.ema50)&(x.ema50<x.ema200)&(x.di_plus<x.di_minus))
    trend = np.select([(x.adx14>25)&up,(x.adx14>25)&down],[1,-1],0)

    # One consecutive tape, ending one slot before the last T. Missing UTC
    # boundaries cannot be silently replaced by older or future observations.
    try:
        rates = np.array([slots[k][0] for k in range(start-93*SLOT,end-SLOT,SLOT)],dtype=float)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("Missing prior funding settlement") from exc
    if not np.isfinite(rates).all():
        raise ValueError("Invalid prior funding settlement")
    windows = np.lib.stride_tricks.sliding_window_view(rates,93)
    recent = windows[:,-3:].mean(axis=1)*10000
    normal = np.median(windows[:,:90],axis=1)*10000
    gap = recent-normal
    tilt = np.select([gap < -TOL_BP, gap > TOL_BP],[1,-1],0)
    return pd.DataFrame(dict(t=t,trend=trend,tilt=tilt,side=np.where(tilt==trend,trend,0),
                             recent_bp=recent,normal_bp=normal,close=close,
                             adx14=x.adx14.to_numpy()))
