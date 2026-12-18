"""Filter daily trend signals using only prior eight-hour funding settlements."""
import numpy as np
import pandas as pd

SLOT = 8 * 3_600_000
TOL_BP = 1e-10


def select(grid: pd.DataFrame, rates: pd.Series) -> pd.DataFrame:
    """Keep a nonzero trend only if the latest three rates support that side."""
    if not grid.index.is_unique or not grid.trend.isin([-1, 0, 1]).all():
        raise ValueError("Expected one signed trend per UTC day")
    t = grid.index.to_numpy(dtype=np.int64)
    if (t % (3*SLOT)).any():
        raise ValueError("Decision timestamps must be UTC midnight in milliseconds")

    # Match exact slots. Missing and duplicate settlements invalidate their windows.
    target = t[:, None] - np.arange(93, 0, -1)*SLOT
    unique = rates[~rates.index.duplicated(keep=False)]
    x = unique.reindex(target.ravel()).to_numpy(dtype=float, na_value=np.nan).reshape(target.shape)
    x = np.where(np.isfinite(x), x, np.nan)
    recent = x[:, -3:].mean(axis=1)*10000
    normal = np.median(x[:, :-3], axis=1)*10000
    missing = ~np.isfinite(recent) | ~np.isfinite(normal)
    gap = recent - normal
    tilt = np.select([gap < -TOL_BP, gap > TOL_BP], [1, -1], default=0)
    trend = grid.trend.to_numpy(dtype=np.int64)
    why = np.select([missing, trend==0, tilt==0, trend!=tilt],
                    ["missing_rates", "no_trend", "flat_rates", "mismatch"], default="pass")
    return grid.assign(recent_bp=recent, normal_bp=normal, tilt=tilt,
                       side=np.where(why=="pass", trend, 0), why=why)
