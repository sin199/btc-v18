"""As-of-close hourly ATR and four-hour levels on the V21 venue tape."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import numpy as np
import pandas as pd

_spec = spec_from_file_location("v21_team_regime", Path(__file__).resolve().parents[1]/"v21-team/regime.py")
_regime = module_from_spec(_spec)
_spec.loader.exec_module(_regime)


def _atr14(high, low, close):
    """The first hourly TR needs a previous close, so the seed is at hour index 14."""
    tr = np.maximum(high[1:], close[:-1]) - np.minimum(low[1:], close[:-1])
    atr = np.full(len(close), np.nan)
    if len(tr) >= 14:
        atr[14] = tr[:14].mean()
        for i in range(15, len(close)):
            atr[i] = atr[i-1] + (tr[i-1]-atr[i-1])/14
    return atr


def levels(bars):
    """Index by UTC completion time. A four-hour bar ending at T excludes the open at T."""
    closed = bars.iloc[:len(bars)//_regime.BLOCK*_regime.BLOCK]
    adx = _regime.classify(closed).adx14
    high = closed.h.to_numpy(dtype=float).reshape(-1,12).max(axis=1)
    low = closed.l.to_numpy(dtype=float).reshape(-1,12).min(axis=1)
    close = closed.c.to_numpy(dtype=float)[11::12]
    hours = _atr14(high, low, close)
    t = closed.t.to_numpy(dtype=np.int64)[_regime.BLOCK-1::_regime.BLOCK]+_regime.STEP
    out = pd.DataFrame(dict(atr=hours[3::4], low4=low.reshape(-1,4).min(axis=1),
                            high4=high.reshape(-1,4).max(axis=1),
                            rising=adx.diff().gt(0).to_numpy(), adx=adx.to_numpy()),
                       index=pd.Index(t, name="t"))
    # Both ADX values must be observed to distinguish flat from unavailable.
    return out.loc[(adx.notna() & adx.shift().notna()).to_numpy()]
