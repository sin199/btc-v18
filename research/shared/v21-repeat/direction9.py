"""R9 common trends on the original and four-hour-shifted settlement clocks."""
from importlib.util import module_from_spec, spec_from_file_location
from operator import index
from pathlib import Path

import numpy as np
import pandas as pd

_spec = spec_from_file_location("v21_levels7", Path(__file__).resolve().parents[1]/"v21-protect/levels7.py")
_levels7 = module_from_spec(_spec)
_spec.loader.exec_module(_levels7)
_regime = _levels7._regime  # The same pinned v21-team/regime.py used by levels7.

HOUR = 3_600_000
SLOT = 8*HOUR
VENUES = ("bn","by")
FIELDS = ("trend","tilt","close","adx14","atr")


def _tilt(slots, t):
    # T itself never qualifies. At 04/12/20 UTC the last settlement was four hours ago.
    last = ((t-1)//SLOT)*SLOT
    try:
        rates = np.array([slots[k][0] for k in range(last[0]-92*SLOT,last[-1]+SLOT,SLOT)],
                         dtype=float)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("Missing prior funding settlement") from exc
    if not np.isfinite(rates).all():
        raise ValueError("Invalid prior funding settlement")
    w = np.lib.stride_tricks.sliding_window_view(rates,93)
    gap = w[:,-3:].mean(axis=1)*10000 - np.median(w[:,:90],axis=1)*10000
    return np.select([gap < -1e-10, gap > 1e-10],[1,-1],0)


def _venue(bars, slots, t):
    origin = int(bars.t.iat[0])
    i = (t-origin)//_regime.STEP-1
    if i[0]+1 < 200*_regime.BLOCK or i[-1]>=len(bars):
        raise ValueError("Missing four-hour warmup or decision close")
    prefix = bars.iloc[:i[-1]+1]
    x = _regime.classify(prefix).loc[i]
    levels = _levels7.levels(prefix)
    prior = levels.loc[t-4*HOUR]
    c = prefix.c.to_numpy()
    close = c[i]
    up = (close>x.ema20)&(x.ema20>x.ema50)&(x.ema50>x.ema200)&(x.di_plus>x.di_minus)
    down = (close<x.ema20)&(x.ema20<x.ema50)&(x.ema50<x.ema200)&(x.di_plus<x.di_minus)
    trend = np.select([(x.adx14>25)&up,(x.adx14>25)&down],[1,-1],0)
    return dict(trend=trend, tilt=_tilt(slots,t), close=close, adx14=x.adx14.to_numpy(),
                atr=levels.loc[t,"atr"].to_numpy(), previous=c[i-_regime.BLOCK],
                high=prior.high4.to_numpy(), low=prior.low4.to_numpy())


def build(data, start, end, shift):
    """Retain neutral rows and count prior selections only in each episode/window."""
    start, end, shift = index(start), index(end), index(shift)
    if start%SLOT or start>=end or shift not in (0,4):
        raise ValueError("Expected an eight-hour start and a shift of zero or four hours")
    t = np.arange(start+shift*HOUR, end-SLOT+1, SLOT, dtype=np.int64)
    columns = ["t"]+[v+"_"+f for f in FIELDS for v in VENUES]
    if not len(t):
        return pd.DataFrame(columns=columns+["side","chosen","episode","age","window","prior",
                                             "vol","adx","phase"])
    views = {v:_venue(*data[v],t) for v in VENUES}
    out = pd.DataFrame({"t":t, **{v+"_"+f:views[v][f] for f in FIELDS for v in VENUES}})
    side = np.where(out.bn_trend==out.by_trend, out.bn_trend, 0)
    active = side!=0
    out["side"] = side
    out["chosen"] = active & (out.bn_tilt==side) & (out.by_tilt==side)

    row = np.arange(len(t))
    first = np.maximum.accumulate(np.where(np.r_[True,side[1:]!=side[:-1]],row,0))
    out["episode"] = np.where(active,t[first],-1)
    out["age"] = np.where(active,row-first+1,0)
    out["window"] = np.where((t-shift*HOUR)%(3*SLOT)==0,"midnight","open")
    past = out.groupby(["episode","window"],sort=False).chosen.cumsum()
    out["prior"] = past-out.chosen.astype(int)
    out["vol"] = (out.bn_atr/out.bn_close + out.by_atr/out.by_close)/2
    out["adx"] = (out.bn_adx14+out.by_adx14)/2

    beyond, advances = active.copy(), active.copy()
    for q in views.values():
        beyond &= np.where(side>0, q["close"]>q["high"], q["close"]<q["low"])
        advances &= np.where(side>0, q["close"]>q["previous"], q["close"]<q["previous"])
    out["phase"] = np.select([~active,beyond,advances],["neutral","break","follow"],"pullback")
    return out
