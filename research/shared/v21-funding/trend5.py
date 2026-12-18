"""V16-style four-hour trend at completed UTC day boundaries."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import numpy as np
import pandas as pd

_spec = spec_from_file_location("v21_team_regime", Path(__file__).resolve().parents[1]/"v21-team/regime.py")
_regime = module_from_spec(_spec)
_spec.loader.exec_module(_regime)

DAY = 86_400_000
FIELDS = ["adx14", "ema20", "ema50", "ema200", "di_plus", "di_minus"]


def signals(bars):
    """One row per completed day, keyed by its UTC closing time in milliseconds."""
    rows_per_day = DAY // _regime.STEP
    complete = bars.iloc[:len(bars)//rows_per_day*rows_per_day]
    states = _regime.classify(complete)
    daily = states.loc[(states.index+1)%rows_per_day==0, FIELDS].copy()
    i = daily.index.to_numpy()
    daily["close"] = complete.c.to_numpy()[i]
    daily.index = pd.Index(complete.t.to_numpy()[i]+_regime.STEP, dtype="int64", name="t")
    # Read the indicators directly. Expansion labels have no priority here.
    ready = (i+1 >= 200*_regime.BLOCK) & (daily.adx14>25)
    up = ((daily.close>daily.ema20) & (daily.ema20>daily.ema50)
          & (daily.ema50>daily.ema200) & (daily.di_plus>daily.di_minus))
    down = ((daily.close<daily.ema20) & (daily.ema20<daily.ema50)
            & (daily.ema50<daily.ema200) & (daily.di_plus<daily.di_minus))
    daily.insert(0,"trend",np.select([ready & up, ready & down],[1,-1],0))
    return daily
